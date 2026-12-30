//! Execute the CLI without a shell. Progress travels back to the Qt thread one event at a time.

use core::pin::Pin;
use cxx_qt::{CxxQtType, Threading};
use cxx_qt_lib::QString;
use serde_json::Value;
use std::{
    fs::File,
    io::{BufRead, BufReader, Read, Write},
    path::{Path, PathBuf},
    process::Stdio,
    thread,
};
use tempfile::TempDir;

#[cxx_qt::bridge]
mod ffi {
    unsafe extern "C++" {
        include!("cxx-qt-lib/qstring.h");
        type QString = cxx_qt_lib::QString;
    }

    #[auto_cxx_name]
    unsafe extern "RustQt" {
        #[qobject]
        #[qml_element]
        #[qproperty(bool, busy)]
        #[qproperty(bool, cancellable)]
        #[qproperty(QString, progress)]
        type Operation = super::OperationRust;

        #[qinvokable]
        fn run(self: Pin<&mut Operation>, args_json: &QString, input: &QString, events: bool);
        #[qinvokable]
        fn cancel(self: Pin<&mut Operation>);
        #[qinvokable]
        fn preview_path(self: Pin<&mut Operation>) -> QString;
        #[qsignal]
        fn finished(self: Pin<&mut Operation>, output: &QString, error: &QString);
    }

    impl cxx_qt::Threading for Operation {}
}

#[derive(Default)]
pub struct OperationRust {
    busy: bool,
    cancellable: bool,
    progress: QString,
    marker: Option<PathBuf>,
    previews: Option<TempDir>,
}

impl ffi::Operation {
    fn run(mut self: Pin<&mut Self>, args_json: &QString, input: &QString, events: bool) {
        if *self.busy() {
            return;
        }
        let Ok(mut args) = serde_json::from_str::<Vec<String>>(&args_json.to_string()) else {
            self.finish(Err("Invalid command arguments.".into()));
            return;
        };
        let cancel = if events {
            match tempfile::tempdir() {
                Ok(dir) => Some(dir),
                Err(_) => {
                    self.finish(Err("Could not create a cancellation file.".into()));
                    return;
                }
            }
        } else {
            None
        };
        if let Some(dir) = &cancel {
            let path = dir.path().join("cancel");
            args.extend([
                "--events".into(),
                "--cancel-file".into(),
                path.to_string_lossy().into_owned(),
            ]);
            self.as_mut().rust_mut().marker = Some(path);
        } else {
            args.push("--json".into());
        }
        self.as_mut().set_progress(QString::default());
        self.as_mut().set_busy(true);
        self.as_mut().set_cancellable(events);
        let qt = self.qt_thread();
        let input = input.to_string();
        let task = thread::Builder::new()
            .name("podcastificator-cli".into())
            .spawn(move || {
                let data = execute(&args, input, events, |message| {
                    let _ = qt.queue(move |mut object| {
                        object
                            .as_mut()
                            .set_progress(QString::from(message.as_str()));
                    });
                });
                drop(cancel);
                let _ = qt.queue(move |object| object.finish(data));
            });
        if task.is_err() {
            self.finish(Err("Could not start the background operation.".into()));
        }
    }

    fn finish(mut self: Pin<&mut Self>, data: Result<Value, String>) {
        self.as_mut().rust_mut().marker = None;
        self.as_mut().set_cancellable(false);
        self.as_mut().set_busy(false);
        match data {
            Ok(record) => self.finished(
                &QString::from(record.to_string().as_str()),
                &QString::default(),
            ),
            Err(message) => self.finished(&QString::default(), &QString::from(message.as_str())),
        }
    }

    fn cancel(mut self: Pin<&mut Self>) {
        if let Some(path) = &self.rust().marker {
            if File::create(path).is_ok() {
                self.as_mut().set_cancellable(false);
                self.set_progress(QString::from("Waiting for a safe stopping point…"));
            }
        }
    }

    fn preview_path(mut self: Pin<&mut Self>) -> QString {
        let mut state = self.as_mut().rust_mut();
        if state.previews.is_none() {
            state.previews = tempfile::tempdir().ok();
        }
        state
            .previews
            .as_ref()
            .map_or_else(QString::default, |dir| {
                QString::from(
                    dir.path()
                        .join(Path::new("preview.wav"))
                        .to_string_lossy()
                        .as_ref(),
                )
            })
    }
}

fn message(record: &Value) -> String {
    record["error"]["message"]
        .as_str()
        .unwrap_or("The command failed.")
        .to_owned()
}

fn execute(
    args: &[String],
    input: String,
    events: bool,
    progress: impl Fn(String),
) -> Result<Value, String> {
    const MAX: u64 = 32 * 1024 * 1024;
    let mut child = crate::cli::command()
        .args(args)
        .stdin(if input.is_empty() {
            Stdio::null()
        } else {
            Stdio::piped()
        })
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .map_err(|e| format!("Could not start the Podcastificator CLI: {e}"))?;
    // The worker owns process lifetime. Keep draining stdout while a large selection is written.
    let writer = child
        .stdin
        .take()
        .map(|mut pipe| thread::spawn(move || pipe.write_all(input.as_bytes())));
    let stdout = child.stdout.take().expect("stdout is piped");
    let result = if events {
        stream(BufReader::new(stdout), MAX, progress)
    } else {
        let mut bytes = Vec::new();
        stdout
            .take(MAX + 1)
            .read_to_end(&mut bytes)
            .map_err(|e| e.to_string())
            .and_then(|_| {
                if bytes.len() as u64 > MAX {
                    Err("CLI response exceeds the size limit.".into())
                } else {
                    decode(&bytes)
                }
            })
    };
    let status = child.wait().map_err(|e| e.to_string());
    if let Some(writer) = writer {
        let _ = writer.join();
    }
    let data = result?;
    if data.get("error").is_some() {
        return Err(message(&data));
    }
    let status = status?;
    let diagnostic = args.first().is_some_and(|arg| arg == "doctor")
        && status.code() == Some(1)
        && data["ok"].as_bool() == Some(false);
    if status.success() || diagnostic {
        Ok(data)
    } else {
        Err("The command failed.".into())
    }
}

fn decode(bytes: &[u8]) -> Result<Value, String> {
    let record: Value =
        serde_json::from_slice(bytes).map_err(|_| "Invalid response from the CLI.")?;
    if record["version"].as_u64() != Some(1) {
        return Err("Incompatible CLI protocol. Expected version 1.".into());
    }
    Ok(record)
}

fn stream(mut input: impl BufRead, limit: u64, progress: impl Fn(String)) -> Result<Value, String> {
    let mut terminal = None;
    let mut bytes = Vec::new();
    loop {
        bytes.clear();
        let read = (&mut input)
            .take(limit + 1)
            .read_until(b'\n', &mut bytes)
            .map_err(|e| e.to_string())?;
        if read == 0 {
            break;
        }
        if read as u64 > limit || terminal.is_some() {
            return Err("Invalid stream from the CLI.".into());
        }
        let record = decode(&bytes)?;
        match record["event"].as_str() {
            Some("started") => (),
            Some("progress") => progress(record["message"].as_str().unwrap_or_default().into()),
            Some("completed") if record["result"].is_object() => {
                terminal = Some(Ok(record["result"].clone()))
            }
            Some("failed") => terminal = Some(Err(message(&record))),
            Some("cancelled") => terminal = Some(Err("Operation cancelled.".into())),
            _ => return Err("Invalid stream from the CLI.".into()),
        }
    }
    terminal.unwrap_or_else(|| Err("The CLI ended without returning a result.".into()))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn protocol_stream_reports_progress_and_completion() {
        let input = br#"{"version":1,"event":"started"}
{"version":1,"event":"progress","message":"Preparing"}
{"version":1,"event":"completed","result":{"duration":3}}
"#;
        let progress = std::cell::RefCell::new(Vec::new());
        assert_eq!(
            stream(&input[..], 1024, |s| progress.borrow_mut().push(s)).unwrap()["duration"],
            3
        );
        assert_eq!(*progress.borrow(), ["Preparing"]);
        assert!(stream(&input[..10], 1024, |_| {}).is_err());
        let cancelled = br#"{"version":1,"event":"cancelled"}"#;
        assert_eq!(
            stream(&cancelled[..], 1024, |_| {}).unwrap_err(),
            "Operation cancelled."
        );
    }
}

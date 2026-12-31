//! Decode the project list without depending on Qt or Python modules.

use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::{
    io::Read,
    process::{Command, Stdio},
    thread,
    time::Duration,
};
use wait_timeout::ChildExt;

const LIMIT: u64 = 32 * 1024 * 1024;

#[derive(Debug, Serialize, Deserialize)]
pub struct Project {
    name: String,
    #[serde(default)]
    path: String,
    title: String,
    #[serde(default)]
    date: String,
    #[serde(default)]
    stage: String,
    #[serde(default)]
    format: String,
    #[serde(default)]
    outdated: bool,
    #[serde(default)]
    error: Option<String>,
}

#[derive(Debug)]
pub enum Failure {
    MissingCli,
    Timeout,
    Command,
    InvalidResponse,
    Incompatible(u64),
}

pub fn decode(bytes: &[u8], success: bool) -> Result<Vec<Project>, Failure> {
    #[derive(Deserialize)]
    struct Envelope {
        version: u64,
        projects: Option<Value>,
        error: Option<Value>,
    }
    let envelope: Envelope = serde_json::from_slice(bytes).map_err(|_| {
        if success {
            Failure::InvalidResponse
        } else {
            Failure::Command
        }
    })?;
    if envelope.version != 1 {
        return Err(Failure::Incompatible(envelope.version));
    }
    if !success || envelope.error.is_some() {
        return Err(Failure::Command);
    }
    serde_json::from_value(envelope.projects.ok_or(Failure::InvalidResponse)?)
        .map_err(|_| Failure::InvalidResponse)
}

pub fn command() -> Command {
    let executable =
        std::env::var_os("PODCASTIFICATOR_CLI").unwrap_or_else(|| "podcastificator".into());
    Command::new(executable)
}

pub fn projects() -> Result<Vec<Project>, Failure> {
    let mut child = command()
        .args(["project", "list", "--json"])
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .map_err(|err| match err.kind() {
            std::io::ErrorKind::NotFound => Failure::MissingCli,
            _ => Failure::Command,
        })?;
    let stdout = child.stdout.take().expect("stdout is piped");
    let reader = thread::spawn(move || {
        let mut bytes = Vec::new();
        stdout.take(LIMIT + 1).read_to_end(&mut bytes)?;
        Ok::<_, std::io::Error>(bytes)
    });
    match child.wait_timeout(Duration::from_secs(30)) {
        Ok(Some(status)) => {
            let bytes = reader
                .join()
                .map_err(|_| Failure::Command)?
                .map_err(|_| Failure::Command)?;
            if bytes.len() as u64 > LIMIT {
                return Err(Failure::InvalidResponse);
            }
            decode(&bytes, status.success())
        }
        outcome => {
            let _ = child.kill();
            let _ = child.wait();
            if outcome.is_ok() {
                Err(Failure::Timeout)
            } else {
                Err(Failure::Command)
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn accepts_empty_and_future_fields() {
        assert!(
            decode(br#"{"version":1,"projects":[]}"#, true)
                .unwrap()
                .is_empty()
        );
        let rows = decode(br#"{"version":1,"projects":[{"name":"one","title":"One","future":true},{"name":"broken","title":"Broken","error":"invalid"}]}"#, true).unwrap();
        assert_eq!(rows[0].name, "one");
        assert!(rows[1].error.is_some());
    }

    #[test]
    fn distinguishes_failure_invalid_and_incompatible() {
        assert!(matches!(
            decode(br#"{"version":2}"#, true),
            Err(Failure::Incompatible(2))
        ));
        assert!(matches!(
            decode(b"broken", true),
            Err(Failure::InvalidResponse)
        ));
        assert!(matches!(
            decode(br#"{"version":1,"error":{}}"#, false),
            Err(Failure::Command)
        ));
        assert!(matches!(
            decode(br#"{"version":1,"projects":[{}]}"#, true),
            Err(Failure::InvalidResponse)
        ));
    }
}

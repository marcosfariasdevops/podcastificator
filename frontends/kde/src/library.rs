use core::pin::Pin;
use cxx_qt::Threading;
use cxx_qt_lib::QString;

use crate::cli::{self, Failure};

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
        #[qproperty(QString, projects_json)]
        #[qproperty(QString, state)]
        #[qproperty(QString, detail)]
        type Library = super::LibraryRust;

        #[qinvokable]
        fn refresh(self: Pin<&mut Library>);
    }

    impl cxx_qt::Threading for Library {}
}

#[derive(Default)]
pub struct LibraryRust {
    projects_json: QString,
    state: QString,
    detail: QString,
}

impl ffi::Library {
    fn refresh(mut self: Pin<&mut Self>) {
        if self.state().to_string() == "loading" {
            return;
        }
        self.as_mut().set_state(QString::from("loading"));
        self.as_mut().set_detail(QString::default());
        let target = self.qt_thread();
        let result = std::thread::Builder::new()
            .name("project-library".into())
            .spawn(move || {
                let result = cli::projects();
                let _ = target.queue(move |mut library| {
                    let (state, detail) = match result {
                        Ok(projects) => {
                            let state = if projects.is_empty() {
                                "empty"
                            } else {
                                "ready"
                            };
                            let data =
                                serde_json::to_string(&projects).expect("only strings and flags");
                            library
                                .as_mut()
                                .set_projects_json(QString::from(data.as_str()));
                            (state, String::new())
                        }
                        Err(error) => match error {
                            Failure::Incompatible(version) => ("incompatible", version.to_string()),
                            Failure::MissingCli => ("missing", String::new()),
                            Failure::Timeout => ("timeout", String::new()),
                            Failure::Command => ("error", String::new()),
                            Failure::InvalidResponse => ("invalid", String::new()),
                        },
                    };
                    library.as_mut().set_detail(QString::from(detail.as_str()));
                    library.set_state(QString::from(state));
                });
            });
        if result.is_err() {
            self.set_state(QString::from("error"));
        }
    }
}

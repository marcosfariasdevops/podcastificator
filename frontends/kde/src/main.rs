mod cli;
mod library;
mod operation;
mod platform;

use cxx_qt_lib::{QGuiApplication, QQmlApplicationEngine, QString, QUrl};
use cxx_qt_lib_extras::QApplication;

fn main() -> std::process::ExitCode {
    let smoke = std::env::args().nth(1).as_deref() == Some("--smoke");
    let mut app = QApplication::new();
    app.pin_mut()
        .set_application_name(&QString::from("Podcastificator"));
    QGuiApplication::set_desktop_file_name(&QString::from("dev.marcosfarias.Podcastificator.Kde"));
    let mut engine = QQmlApplicationEngine::new();
    platform::ffi::choose_style(&engine);
    engine.pin_mut().load(&QUrl::from(
        "qrc:/qt/qml/dev/marcosfarias/podcastificator/qml/Main.qml",
    ));
    if !platform::ffi::loaded(&engine) {
        return std::process::ExitCode::FAILURE;
    }
    if smoke {
        platform::ffi::verify_library(&engine);
    }
    let code = app.pin_mut().exec();
    drop(engine);
    drop(app);
    std::process::ExitCode::from(code as u8)
}

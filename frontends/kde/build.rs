use cxx_qt_build::{CxxQtBuilder, QmlModule};

fn main() {
    CxxQtBuilder::new_qml_module(
        QmlModule::new("dev.marcosfarias.podcastificator").qml_files([
            "qml/Main.qml",
            "qml/EpisodePage.qml",
            "qml/SetupPage.qml",
        ]),
    )
    .file("src/library.rs")
    .file("src/operation.rs")
    .file("src/platform.rs")
    .cpp_file("src/platform.cpp")
    .qt_module("Widgets")
    .qt_module("Quick")
    .qt_module("QuickControls2")
    .build();
}

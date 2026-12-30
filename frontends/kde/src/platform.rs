#[cxx_qt::bridge]
pub mod ffi {
    unsafe extern "C++" {
        include!("cxx-qt-lib/qqmlapplicationengine.h");
        type QQmlApplicationEngine = cxx_qt_lib::QQmlApplicationEngine;
        include!("src/platform.h");

        fn choose_style(engine: &QQmlApplicationEngine);
        fn loaded(engine: &QQmlApplicationEngine) -> bool;
        fn verify_library(engine: &QQmlApplicationEngine);
    }
}

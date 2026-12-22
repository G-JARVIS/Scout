// Keeps a console window from appearing behind the shell in release builds.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

fn main() {
    scout_desktop_lib::run()
}

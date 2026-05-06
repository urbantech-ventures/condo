import SwiftUI

@main
struct CondoApp: App {
    @StateObject private var vm = AppViewModel()

    var body: some Scene {
        WindowGroup {
            ContentView()
                .environmentObject(vm)
                .task {
                    await vm.initialize()
                    await vm.loadLocales()
                }
        }
        #if os(macOS)
        .defaultSize(width: 1200, height: 800)
        .commands {
            CommandGroup(replacing: .newItem) { }
            CommandMenu("Directory") {
                Button("Refresh") {
                    Task { await vm.loadDirectory() }
                }
                .keyboardShortcut("r", modifiers: .command)

                Button("Search") {
                    // Focus search handled by view
                }
                .keyboardShortcut("f", modifiers: .command)
            }
        }
        #endif
    }
}

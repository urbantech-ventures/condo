import SwiftUI

struct SetupView: View {
    @EnvironmentObject var vm: AppViewModel

    @State private var serverUrl: String = ""
    @State private var isTesting: Bool = false
    @State private var connectionResult: Bool? = nil
    @State private var errorMessage: String? = nil

    var body: some View {
        #if os(tvOS)
        tvOSBody
        #else
        standardBody
        #endif
    }

    // MARK: - Standard (iOS / macOS)

    private var standardBody: some View {
        VStack {
            Spacer()

            VStack(spacing: 0) {
                // Brand
                Text(".condo")
                    .font(.system(size: 40, weight: .bold, design: .monospaced))
                    .foregroundColor(.condoPurple)

                Text("Local Web Directory")
                    .font(.title3)
                    .foregroundColor(.secondary)
                    .padding(.top, 8)

                // Server icon
                Image(systemName: "server.rack")
                    .font(.system(size: 48))
                    .foregroundColor(.condoPurple500)
                    .padding(.top, 32)

                Text("Connect to your .condo instance")
                    .font(.body)
                    .foregroundColor(.primary)
                    .padding(.top, 16)

                // URL Input
                TextField("http://192.168.x.x:8787", text: $serverUrl)
                    .textFieldStyle(.roundedBorder)
                    #if os(iOS)
                    .keyboardType(.URL)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    #endif
                    .padding(.top, 24)
                    .onChange(of: serverUrl) { _, _ in
                        connectionResult = nil
                        errorMessage = nil
                    }

                // Connect button
                Button(action: connect) {
                    HStack {
                        if isTesting {
                            ProgressView()
                                .controlSize(.small)
                                #if os(iOS)
                                .tint(.white)
                                #endif
                            Text("Connecting...")
                        } else {
                            Text("Connect")
                                .fontWeight(.semibold)
                        }
                    }
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 14)
                }
                .buttonStyle(.borderedProminent)
                .tint(.condoPurple)
                .disabled(isTesting || serverUrl.isEmpty)
                .padding(.top, 24)

                // Success message
                if connectionResult == true {
                    HStack {
                        Image(systemName: "checkmark.circle.fill")
                            .foregroundColor(.scoreGreen)
                        Text("Connected successfully")
                            .foregroundColor(.scoreGreen)
                    }
                    .padding(.top, 16)
                }

                // Error message
                if let error = errorMessage {
                    Text(error)
                        .foregroundColor(.errorRed)
                        .multilineTextAlignment(.center)
                        .padding(.top, 16)
                }
            }
            .padding(32)
            #if os(iOS)
            .background(Color.systemBackground)
            .clipShape(RoundedRectangle(cornerRadius: 16))
            .shadow(color: .black.opacity(0.1), radius: 8)
            #endif

            Spacer()
        }
        .padding(24)
        #if os(macOS)
        .frame(maxWidth: 500)
        .frame(maxWidth: .infinity)
        #endif
    }

    // MARK: - tvOS

    #if os(tvOS)
    private var tvOSBody: some View {
        VStack(spacing: 40) {
            Spacer()

            Text(".condo")
                .font(.system(size: 72, weight: .bold, design: .monospaced))
                .foregroundColor(.condoPurple)

            Text("Local Web Directory")
                .font(.title2)
                .foregroundColor(.secondary)

            Image(systemName: "server.rack")
                .font(.system(size: 80))
                .foregroundColor(.condoPurple500)

            Text("Connect to your .condo instance")
                .font(.title3)

            TextField("Server URL", text: $serverUrl)
                .frame(maxWidth: 600)

            Button(action: connect) {
                HStack {
                    if isTesting {
                        ProgressView()
                        Text("Connecting...")
                    } else {
                        Text("Connect")
                            .fontWeight(.semibold)
                    }
                }
                .frame(width: 300)
            }
            .disabled(isTesting || serverUrl.isEmpty)

            if connectionResult == true {
                HStack {
                    Image(systemName: "checkmark.circle.fill")
                        .foregroundColor(.scoreGreen)
                    Text("Connected successfully")
                        .foregroundColor(.scoreGreen)
                }
            }

            if let error = errorMessage {
                Text(error)
                    .foregroundColor(.errorRed)
            }

            Spacer()
        }
    }
    #endif

    // MARK: - Actions

    private func connect() {
        guard !serverUrl.isEmpty else {
            errorMessage = "Please enter a server URL"
            return
        }
        isTesting = true
        connectionResult = nil
        errorMessage = nil

        let cleanUrl = serverUrl.trimmingCharacters(in: CharacterSet(charactersIn: "/"))
        vm.setInstance(cleanUrl)

        Task {
            let connected = await vm.api.testConnection()
            isTesting = false
            if connected {
                connectionResult = true
                vm.isConnected = true
                // Check if already logged in
                await vm.checkConnection()
            } else {
                connectionResult = false
                errorMessage = "Could not connect to server"
            }
        }
    }
}

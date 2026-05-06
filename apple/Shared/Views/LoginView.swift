import SwiftUI

struct LoginView: View {
    @EnvironmentObject var vm: AppViewModel

    @State private var username: String = ""
    @State private var password: String = ""
    @State private var rememberMe: Bool = false
    @State private var passwordVisible: Bool = false
    @State private var isLoading: Bool = false
    @State private var errorMessage: String? = nil
    @State private var showRegister: Bool = false

    var body: some View {
        #if os(tvOS)
        tvOSBody
        #else
        standardBody
        #endif
    }

    // MARK: - Standard (iOS / macOS)

    private var standardBody: some View {
        ScrollView {
            VStack(spacing: 0) {
                Spacer(minLength: 40)

                // Brand
                Text(".condo")
                    .font(.system(size: 36, weight: .bold, design: .monospaced))
                    .foregroundColor(.condoPurple)

                Text(vm.instanceUrl)
                    .font(.caption)
                    .foregroundColor(.secondary)
                    .padding(.top, 4)

                // Login card
                VStack(spacing: 16) {
                    Text("Sign In")
                        .font(.title2)
                        .fontWeight(.semibold)

                    TextField("Username", text: $username)
                        .textFieldStyle(.roundedBorder)
                        #if os(iOS)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        #endif
                        .onChange(of: username) { _, _ in errorMessage = nil }

                    HStack {
                        Group {
                            if passwordVisible {
                                TextField("Password", text: $password)
                            } else {
                                SecureField("Password", text: $password)
                            }
                        }
                        .textFieldStyle(.roundedBorder)
                        .onChange(of: password) { _, _ in errorMessage = nil }

                        Button {
                            passwordVisible.toggle()
                        } label: {
                            Image(systemName: passwordVisible ? "eye" : "eye.slash")
                                .foregroundColor(.secondary)
                        }
                        .buttonStyle(.plain)
                    }

                    Toggle("Remember me", isOn: $rememberMe)
                        .tint(.condoPurple)

                    if let error = errorMessage {
                        Text(error)
                            .foregroundColor(.errorRed)
                            .font(.callout)
                            .multilineTextAlignment(.center)
                    }

                    Button(action: doLogin) {
                        HStack {
                            if isLoading {
                                ProgressView()
                                    .controlSize(.small)
                                    #if os(iOS)
                                    .tint(.white)
                                    #endif
                                Text("Signing in...")
                            } else {
                                Text("Sign In")
                                    .fontWeight(.semibold)
                            }
                        }
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 14)
                    }
                    .buttonStyle(.borderedProminent)
                    .tint(.condoPurple)
                    .disabled(isLoading)
                }
                .padding(24)
                #if os(iOS)
                .background(Color.systemBackground)
                .clipShape(RoundedRectangle(cornerRadius: 16))
                .shadow(color: .black.opacity(0.1), radius: 4)
                #endif
                .padding(.top, 32)

                // Register link
                HStack {
                    Text("Don't have an account?")
                        .foregroundColor(.secondary)
                    Button("Register") {
                        showRegister = true
                    }
                    .foregroundColor(.condoPurple)
                    .fontWeight(.semibold)
                }
                .padding(.top, 24)

                Spacer(minLength: 40)
            }
            .padding(24)
            #if os(macOS)
            .frame(maxWidth: 450)
            .frame(maxWidth: .infinity)
            #endif
        }
        .sheet(isPresented: $showRegister) {
            RegisterView()
        }
    }

    // MARK: - tvOS

    #if os(tvOS)
    private var tvOSBody: some View {
        VStack(spacing: 40) {
            Spacer()

            Text(".condo")
                .font(.system(size: 60, weight: .bold, design: .monospaced))
                .foregroundColor(.condoPurple)

            Text("Sign In")
                .font(.title)

            TextField("Username", text: $username)
                .frame(maxWidth: 500)

            SecureField("Password", text: $password)
                .frame(maxWidth: 500)

            if let error = errorMessage {
                Text(error)
                    .foregroundColor(.errorRed)
            }

            Button(action: doLogin) {
                HStack {
                    if isLoading {
                        ProgressView()
                        Text("Signing in...")
                    } else {
                        Text("Sign In")
                            .fontWeight(.semibold)
                    }
                }
                .frame(width: 300)
            }
            .disabled(isLoading)

            Button("Create Account") {
                showRegister = true
            }

            Spacer()
        }
        .sheet(isPresented: $showRegister) {
            RegisterView()
        }
    }
    #endif

    // MARK: - Actions

    private func doLogin() {
        guard !username.isEmpty, !password.isEmpty else {
            errorMessage = "Please enter username and password"
            return
        }
        isLoading = true
        errorMessage = nil

        Task {
            let error = await vm.login(username: username, password: password, remember: rememberMe)
            isLoading = false
            if let error {
                errorMessage = error
            }
        }
    }
}

import SwiftUI

struct RegisterView: View {
    @EnvironmentObject var vm: AppViewModel
    @Environment(\.dismiss) var dismiss

    @State private var username = ""
    @State private var email = ""
    @State private var password = ""
    @State private var confirmPassword = ""
    @State private var passwordVisible = false
    @State private var isLoading = false
    @State private var errorMessage: String? = nil
    @State private var selectedInterests: Set<String> = []
    @State private var emailFreq = "weekly"
    @State private var step = 1
    @State private var verificationCode = ""

    private let freqOptions = ["daily", "weekly", "monthly"]

    var body: some View {
        #if os(tvOS)
        tvOSBody
        #else
        NavigationStack {
            standardBody
                .navigationTitle(step == 1 ? "Create Account" : "Verify Email")
                #if os(iOS)
                .navigationBarTitleDisplayMode(.inline)
                #endif
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) {
                        Button("Cancel") { dismiss() }
                    }
                }
        }
        #endif
    }

    private var standardBody: some View {
        ScrollView {
            VStack(spacing: 16) {
                // Brand
                Text(".condo")
                    .font(.system(size: 32, weight: .bold, design: .monospaced))
                    .foregroundColor(.condoPurple)

                Text(vm.instanceUrl)
                    .font(.caption)
                    .foregroundColor(.secondary)

                if step == 1 {
                    step1Form
                } else {
                    step2Verify
                }

                // Sign in link
                HStack {
                    Text("Already have an account?")
                        .foregroundColor(.secondary)
                    Button("Sign in") { dismiss() }
                        .foregroundColor(.condoPurple)
                        .fontWeight(.semibold)
                }
                .padding(.top, 16)
            }
            .padding(24)
            #if os(macOS)
            .frame(maxWidth: 500)
            .frame(maxWidth: .infinity)
            #endif
        }
    }

    // MARK: - Step 1: Form

    private var step1Form: some View {
        VStack(spacing: 12) {
            TextField("Username", text: $username)
                .textFieldStyle(.roundedBorder)
                #if os(iOS)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
                #endif

            TextField("Email", text: $email)
                .textFieldStyle(.roundedBorder)
                #if os(iOS)
                .keyboardType(.emailAddress)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
                #endif

            HStack {
                Group {
                    if passwordVisible {
                        TextField("Password", text: $password)
                    } else {
                        SecureField("Password", text: $password)
                    }
                }
                .textFieldStyle(.roundedBorder)

                Button {
                    passwordVisible.toggle()
                } label: {
                    Image(systemName: passwordVisible ? "eye" : "eye.slash")
                        .foregroundColor(.secondary)
                }
                .buttonStyle(.plain)
            }

            Text("Minimum 8 characters")
                .font(.caption)
                .foregroundColor(.secondary)
                .frame(maxWidth: .infinity, alignment: .leading)

            SecureField("Confirm Password", text: $confirmPassword)
                .textFieldStyle(.roundedBorder)

            if !confirmPassword.isEmpty && password != confirmPassword {
                Text("Passwords do not match")
                    .font(.caption)
                    .foregroundColor(.errorRed)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }

            // Interest selection
            VStack(alignment: .leading, spacing: 8) {
                Text("Select your interests")
                    .font(.subheadline)
                    .fontWeight(.semibold)

                if vm.categoryList.isEmpty {
                    Text("Loading categories...")
                        .font(.caption)
                        .foregroundColor(.secondary)
                } else {
                    interestPills
                }
            }
            .padding(.top, 8)

            // Email frequency
            VStack(alignment: .leading, spacing: 8) {
                Text("Email digest frequency")
                    .font(.subheadline)
                    .fontWeight(.semibold)

                HStack(spacing: 8) {
                    ForEach(freqOptions, id: \.self) { freq in
                        Button {
                            emailFreq = freq
                        } label: {
                            Text(freq.capitalized)
                                .font(.callout)
                                .fontWeight(emailFreq == freq ? .semibold : .regular)
                                .padding(.horizontal, 12)
                                .padding(.vertical, 6)
                                .background(emailFreq == freq ? Color.condoPurple : Color.condoPurple100)
                                .foregroundColor(emailFreq == freq ? .white : .condoPurple)
                                .clipShape(Capsule())
                        }
                        .buttonStyle(.plain)
                    }
                }
            }
            .padding(.top, 8)

            if let error = errorMessage {
                Text(error)
                    .foregroundColor(.errorRed)
                    .font(.callout)
                    .multilineTextAlignment(.center)
            }

            Button(action: sendCode) {
                HStack {
                    if isLoading {
                        ProgressView()
                            .controlSize(.small)
                            #if os(iOS)
                            .tint(.white)
                            #endif
                        Text("Sending code...")
                    } else {
                        Text("Send Verification Code")
                            .fontWeight(.semibold)
                    }
                }
                .frame(maxWidth: .infinity)
                .padding(.vertical, 14)
            }
            .buttonStyle(.borderedProminent)
            .tint(.condoPurple)
            .disabled(isLoading)
            .padding(.top, 8)
        }
        .task {
            await vm.loadCategories()
        }
    }

    // MARK: - Interest Pills

    private var interestPills: some View {
        let slugs = vm.categoryList.keys.sorted()
        return FlowLayout(spacing: 8) {
            ForEach(Array(slugs.enumerated()), id: \.element) { index, slug in
                let isSelected = selectedInterests.contains(slug)
                let color = pillColors[index % pillColors.count]

                Button {
                    if isSelected {
                        selectedInterests.remove(slug)
                    } else {
                        selectedInterests.insert(slug)
                    }
                } label: {
                    Text(slug.replacingOccurrences(of: "-", with: " ").capitalized)
                        .font(.caption)
                        .fontWeight(.medium)
                        .padding(.horizontal, 14)
                        .padding(.vertical, 6)
                        .background(isSelected ? color : .clear)
                        .foregroundColor(isSelected ? .white : color)
                        .overlay(
                            Capsule()
                                .stroke(color, lineWidth: isSelected ? 0 : 1)
                        )
                        .clipShape(Capsule())
                }
                .buttonStyle(.plain)
            }
        }
    }

    // MARK: - Step 2: Verify

    private var step2Verify: some View {
        VStack(spacing: 16) {
            Text("A 6-digit code was sent to \(email)")
                .foregroundColor(.secondary)
                .multilineTextAlignment(.center)

            TextField("6-digit code", text: $verificationCode)
                .textFieldStyle(.roundedBorder)
                #if os(iOS)
                .keyboardType(.numberPad)
                #endif
                .onChange(of: verificationCode) { _, newValue in
                    let filtered = newValue.filter { $0.isNumber }
                    if filtered.count > 6 {
                        verificationCode = String(filtered.prefix(6))
                    } else {
                        verificationCode = filtered
                    }
                    errorMessage = nil
                }

            if let error = errorMessage {
                Text(error)
                    .foregroundColor(.errorRed)
                    .font(.callout)
            }

            Button(action: verify) {
                HStack {
                    if isLoading {
                        ProgressView()
                            .controlSize(.small)
                            #if os(iOS)
                            .tint(.white)
                            #endif
                        Text("Verifying...")
                    } else {
                        Text("Verify & Create Account")
                            .fontWeight(.semibold)
                    }
                }
                .frame(maxWidth: .infinity)
                .padding(.vertical, 14)
            }
            .buttonStyle(.borderedProminent)
            .tint(.condoPurple)
            .disabled(isLoading)

            Button("Back to form") {
                step = 1
                verificationCode = ""
                errorMessage = nil
            }
            .foregroundColor(.condoPurple)
        }
    }

    // MARK: - tvOS

    #if os(tvOS)
    private var tvOSBody: some View {
        VStack(spacing: 30) {
            Text(".condo")
                .font(.system(size: 48, weight: .bold, design: .monospaced))
                .foregroundColor(.condoPurple)

            Text("Create Account")
                .font(.title)

            TextField("Username", text: $username)
                .frame(maxWidth: 500)
            TextField("Email", text: $email)
                .frame(maxWidth: 500)
            SecureField("Password", text: $password)
                .frame(maxWidth: 500)
            SecureField("Confirm Password", text: $confirmPassword)
                .frame(maxWidth: 500)

            if let error = errorMessage {
                Text(error).foregroundColor(.errorRed)
            }

            Button("Send Verification Code", action: sendCode)
                .disabled(isLoading)

            Button("Cancel") { dismiss() }
        }
    }
    #endif

    // MARK: - Actions

    private func sendCode() {
        guard !username.isEmpty else { errorMessage = "Please enter a username"; return }
        guard !email.isEmpty else { errorMessage = "Please enter an email"; return }
        guard email.contains("@") else { errorMessage = "Please enter a valid email"; return }
        guard !password.isEmpty else { errorMessage = "Please enter a password"; return }
        guard password.count >= 8 else { errorMessage = "Password must be at least 8 characters"; return }
        guard password == confirmPassword else { errorMessage = "Passwords do not match"; return }

        isLoading = true
        errorMessage = nil

        Task {
            let error = await vm.sendVerificationCode(
                username: username,
                password: password,
                email: email,
                interests: Array(selectedInterests),
                emailFreq: emailFreq
            )
            isLoading = false
            if let error {
                errorMessage = error
            } else {
                step = 2
            }
        }
    }

    private func verify() {
        guard verificationCode.count == 6 else {
            errorMessage = "Please enter the 6-digit code"
            return
        }
        isLoading = true
        errorMessage = nil

        Task {
            let error = await vm.verifyCode(email: email, code: verificationCode)
            isLoading = false
            if let error {
                errorMessage = error
            } else {
                dismiss()
            }
        }
    }
}

// MARK: - Flow Layout

struct FlowLayout: Layout {
    var spacing: CGFloat = 8

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let result = layout(proposal: proposal, subviews: subviews)
        return result.size
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        let result = layout(proposal: proposal, subviews: subviews)
        for (index, position) in result.positions.enumerated() {
            subviews[index].place(at: CGPoint(x: bounds.minX + position.x, y: bounds.minY + position.y),
                                  proposal: .unspecified)
        }
    }

    private func layout(proposal: ProposedViewSize, subviews: Subviews) -> (size: CGSize, positions: [CGPoint]) {
        let maxWidth = proposal.width ?? .infinity
        var positions: [CGPoint] = []
        var x: CGFloat = 0
        var y: CGFloat = 0
        var rowHeight: CGFloat = 0

        for subview in subviews {
            let size = subview.sizeThatFits(.unspecified)
            if x + size.width > maxWidth && x > 0 {
                x = 0
                y += rowHeight + spacing
                rowHeight = 0
            }
            positions.append(CGPoint(x: x, y: y))
            x += size.width + spacing
            rowHeight = max(rowHeight, size.height)
        }

        return (CGSize(width: maxWidth, height: y + rowHeight), positions)
    }
}

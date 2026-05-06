import SwiftUI

struct NotificationsView: View {
    @EnvironmentObject var vm: AppViewModel

    var body: some View {
        VStack(spacing: 0) {
            // Mark all read
            if !vm.notifications.isEmpty && vm.unreadCount > 0 {
                HStack {
                    Spacer()
                    Button {
                        Task { await vm.markAllRead() }
                    } label: {
                        HStack(spacing: 4) {
                            Image(systemName: "checkmark.circle")
                                .font(.caption)
                            Text("Mark all read")
                                .font(.callout)
                        }
                        .foregroundColor(.condoPurple)
                    }
                    .buttonStyle(.plain)
                }
                .padding(.horizontal, 16)
                .padding(.vertical, 8)
            }

            if vm.notifications.isEmpty {
                ContentUnavailableView {
                    Label("No notifications", systemImage: "bell")
                } description: {
                    Text("You're all caught up")
                }
            } else {
                List {
                    ForEach(vm.notifications) { notification in
                        notificationItem(notification)
                            .listRowInsets(EdgeInsets(top: 4, leading: 16, bottom: 4, trailing: 16))
                            .listRowSeparator(.hidden)
                    }
                }
                .listStyle(.plain)
            }
        }
        .task {
            await vm.loadNotifications()
        }
    }

    private func notificationItem(_ notification: AppNotification) -> some View {
        HStack(alignment: .top, spacing: 12) {
            // Unread indicator
            if !notification.read {
                Circle()
                    .fill(Color.condoPurple)
                    .frame(width: 8, height: 8)
                    .padding(.top, 6)
            }

            // Icon
            Image(systemName: notificationIcon(notification.type))
                .foregroundColor(notificationColor(notification.type))
                .frame(width: 24)

            // Content
            VStack(alignment: .leading, spacing: 4) {
                Text(notification.message)
                    .font(.callout)
                    .fontWeight(notification.read ? .regular : .medium)

                Text(formatTimestamp(notification.created_at))
                    .font(.caption)
                    .foregroundColor(.secondary)
            }

            Spacer()
        }
        .padding(12)
        .background(notification.read ? Color.systemBackground : Color.condoPurple50)
        .clipShape(RoundedRectangle(cornerRadius: 8))
        .onTapGesture {
            if !notification.read {
                Task { await vm.markRead(id: notification.id) }
            }
        }
    }

    private func notificationIcon(_ type: String) -> String {
        switch type {
        case "trend_change": return "chart.line.uptrend.xyaxis"
        case "new_match": return "star.fill"
        default: return "bell.fill"
        }
    }

    private func notificationColor(_ type: String) -> Color {
        switch type {
        case "trend_change": return .condoPurple600
        case "new_match": return .scoreYellow
        default: return .secondary
        }
    }

    private func formatTimestamp(_ timestamp: String) -> String {
        if timestamp.count >= 16 {
            return String(timestamp.prefix(10)) + " " + String(timestamp.dropFirst(11).prefix(5))
        }
        return timestamp
    }
}

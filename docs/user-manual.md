# TaskMate — User Manual

## 1. Start the application

The server must be running before users connect. Start the server first, then open one or more TaskMate desktop clients. The login form accepts the server host and port.

## 2. Create an account

1. Select **Create account** on the login screen.
2. Enter a username (3–24 characters; letters, numbers, `.`, `_`, `-`).
3. Enter a password (8–128 characters) and confirm it.
4. Select **Create account**.
5. Return to the login screen and sign in.

## 3. Log in

Enter username and password. Confirm the server host and TCP port, then select **Log in**. When authentication succeeds, the dashboard displays the signed-in username and connection status.

## 4. Manage shared tasks

Open the **Tasks** tab.

- **New task:** create a task with title, optional description, and priority.
- **Edit details:** available only for the task creator; change title, description, and priority.
- **Change status:** any signed-in member can choose `TODO`, `IN_PROGRESS`, or `DONE`.
- **Delete:** available only for the task creator and requires confirmation.
- **Refresh:** reload the shared task list from the server.

Task changes are published by the server to connected authenticated clients.

## 5. Use Team Chat

Open **Team Chat**, type a message, and press Enter or select Send. Messages are shared with all connected authenticated members and saved in SQLite. The latest history is loaded when the chat screen opens.

## 6. Log out and close

Select **Log out** to revoke the current server session. Closing the application also closes its TCP connection. If the server goes down, the application shows a connection warning and returns to the login screen; reconnect and log in again after the server is available.

## 7. Permissions summary

| Action | Any signed-in member | Task creator |
|---|---:|---:|
| View shared tasks | Yes | Yes |
| Create task | Yes | Yes |
| Change task status | Yes | Yes |
| Edit title/description/priority | No | Yes |
| Delete task | No | Yes |
| Read/send shared chat | Yes | Yes |

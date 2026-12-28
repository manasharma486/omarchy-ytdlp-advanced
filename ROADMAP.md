# Next feature release · v4.3.0

## Connect Spotify

Planned for Tools → Spotify. Let users sign in through their browser and import a playlist they own without copying an access token or client secret.

- Use Spotify authorization code flow with PKCE and a registered loopback redirect. Validate state and handle denied consent, timeouts and expired sessions.
- Request only the playlist read permissions needed for the selected import. Show which account is connected and provide Disconnect. Keep refresh tokens in the system keyring, with a session-only fallback. Keep secrets out of logs and exports.
- Verify Spotify app access and distribution eligibility before promising sign-in for everyone. Explain account restrictions and keep CSV import available if access is unavailable.
- Test a public and a private playlist, reconnect, cancellation, and offline import. Preserve track order and duplicates. Import metadata only.

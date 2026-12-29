# Roadmap

## Connect Spotify: cancelled

Signing in to Spotify from the panel (authorization code flow with PKCE, planned for v4.3.0) will not be built, and the existing import through Spotify API credentials was removed in v4.3.0.

The decision: nobody should have to hand credentials to this plugin to get a track list. A playlist is imported from a file instead, either a CSV saved by Exportify in your browser or your own CSV or JSON. The plugin makes no request to Spotify and stores no Spotify sign-in. See [SPOTIFY.md](SPOTIFY.md).

Nothing else is planned here yet.

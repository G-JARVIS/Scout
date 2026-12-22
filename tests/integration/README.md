# Integration tests

Two or more real components wired together, with only the edges faked: recorded
audio in place of a microphone, a fake LLM in place of a provider, a temporary
database file in place of `%LOCALAPPDATA%`.

Nothing here may reach the network, touch the real database, or drive the real
desktop.

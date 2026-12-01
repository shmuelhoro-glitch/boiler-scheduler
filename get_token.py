"""Run once on your PC: opens a browser, you approve, prints the refresh token.
Needs client_secret.json (downloaded from Google Cloud) in this folder."""
from google_auth_oauthlib.flow import InstalledAppFlow

flow = InstalledAppFlow.from_client_secrets_file(
    "client_secret.json", ["https://www.googleapis.com/auth/assistant-sdk-prototype"]
)
creds = flow.run_local_server(port=0)
print("\nGOOGLE_CLIENT_ID     =", creds.client_id)
print("GOOGLE_CLIENT_SECRET =", creds.client_secret)
print("GOOGLE_REFRESH_TOKEN =", creds.refresh_token)

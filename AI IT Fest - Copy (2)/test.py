import datetime
import os.path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
# You need to import this for batch requests!
from googleapiclient.http import BatchHttpRequest

SCOPES = ["https://www.googleapis.com/auth/calendar"]


# 2. Define the callback function for the batch request
def callback(request_id, response, exception):
    if exception:
        # Handle error
        print(f"Error for request {request_id}: {exception}")
    else:
        # Handle success
        print(f"Request {request_id} successful. Event created: {response.get('htmlLink')}")


def main():
  creds = None
  if os.path.exists("token.json"):
    creds = Credentials.from_authorized_user_file("token.json", SCOPES)
  if not creds or not creds.valid:
    if creds and creds.expired and creds.refresh_token:
      creds.refresh(Request())
    else:
      flow = InstalledAppFlow.from_client_secrets_file(
          "credentials.json", SCOPES
      )
      creds = flow.run_local_server(port=0)
    with open("token.json", "w") as token:
      token.write(creds.to_json())

  try:
    service = build("calendar", "v3", credentials=creds)

    # The same list of events from the previous example
    events_to_create = [
        {
            'summary': 'Project Kick-off',
            'location': 'Virtual',
            'description': 'Kick-off meeting for the new project.',
            'start': {'dateTime': '2025-11-03T10:00:00-07:00', 'timeZone': 'America/Los_Angeles'},
            'end': {'dateTime': '2025-11-03T11:00:00-07:00', 'timeZone': 'America/Los_Angeles'},
        },
        {
            'summary': 'Team Lunch',
            'location': 'The Cafeteria',
            'description': 'Weekly team lunch.',
            'start': {'dateTime': '2025-11-05T12:30:00-07:00', 'timeZone': 'America/Los_Angeles'},
            'end': {'dateTime': '2025-11-05T13:30:00-07:00', 'timeZone': 'America/Los_Angeles'},
        },
        {
            'summary': 'Code Review',
            'location': 'Virtual',
            'description': 'Reviewing the latest pull requests.',
            'start': {'dateTime': '2025-11-07T15:00:00-07:00', 'timeZone': 'America/Los_Angeles'},
            'end': {'dateTime': '2025-11-07T16:00:00-07:00', 'timeZone': 'America/Los_Angeles'},
        }
    ]    

    # 1. Initialize the batch request object
    batch = service.new_batch_http_request(callback=callback)

    # 3. Loop through events and add them to the batch
    for event_body in events_to_create:
        batch.add(service.events().insert(calendarId='primary', body=event_body))

    # 4. Execute the batch request
    print("--- Executing Batch Request ---")
    batch.execute()
    print("--- Batch Execution Complete ---")


  except HttpError as error:
    print(f"An error occurred: {error}")

if __name__ == "__main__":
  main()
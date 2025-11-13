# func.py

# HEYA, do pip install google-genai tenacity python-dotenv serpapi google-api-python-client google-auth-httplib2 google-auth-oauthlib beautifulsoup4 requests Pillow if u havent already
# Setup a file, .env first!

from dotenv import load_dotenv
import os
import json
import pathlib
import requests
import datetime
from datetime import date
import os.path

from flask import Flask

# --- Google & AI Imports ---
from google import genai
from google.genai import types
from serpapi import GoogleSearch

# --- Resiliency Imports ---
from tenacity import retry, stop_after_attempt, wait_random_exponential, retry_if_exception_type
from google.api_core.exceptions import ResourceExhausted, ServiceUnavailable

# --- Web & Parsing Imports ---
from bs4 import BeautifulSoup
from PIL import Image

# --- Google Calendar Imports ---
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

# --- IMPORTANT: Your custom prompt logic ---
import content
# -------------------------------------------


# --- Configuration ---
app = Flask(__name__) # This is included but not used in the command-line version
modeluse = "gemini-2.5-flash" # Switched to 1.5-flash as it's a common and robust model

load_dotenv()
api_key_env = os.getenv("GEMINI_API_KEY")
if not api_key_env:
    raise ValueError("GEMINI_API_KEY not found in .env file. Please set it.")
client = genai.Client(api_key=api_key_env)

# --- Standard Retry Decorator for all API calls ---
api_retry = retry(
    retry=(retry_if_exception_type(ResourceExhausted) | retry_if_exception_type(ServiceUnavailable)),
    wait=wait_random_exponential(multiplier=1, max=30),
    stop=stop_after_attempt(5)
)
# ----------------------------------------------------


def authenticate_google_calendar():
    SCOPES = ["https://www.googleapis.com/auth/calendar"]
    creds = None
    if os.path.exists("token.json"):
        creds = Credentials.from_authorized_user_file("token.json", SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except Exception as e:
                print(f"-> Error refreshing token: {e}. Please re-authenticate.")
                flow = InstalledAppFlow.from_client_secrets_file("credentials.json", SCOPES)
                creds = flow.run_local_server(port=0)
        else:
            flow = InstalledAppFlow.from_client_secrets_file("credentials.json", SCOPES)
            creds = flow.run_local_server(port=0)
        with open("token.json", "w") as token:
            token.write(creds.to_json())
    try:
        service = build("calendar", "v3", credentials=creds)
        print("-> Google Calendar authentication successful.")
        return service
    except HttpError as error:
        print(f"-> An error occurred during authentication: {error}")
        return None

def create_calendar_events(service, events_to_create: list):
    if not service or not events_to_create: return False
    
    batch = service.new_batch_http_request()
    for event_body in events_to_create:
        batch.add(service.events().insert(calendarId='primary', body=event_body))
    try:
        print("--- Executing Batch Request to Google Calendar ---")
        batch.execute()
        print("--- Batch Execution Complete ---")
        return True
    except Exception as e:
        print(f"-> An error occurred during batch execution: {e}")
        return False

@api_retry
def generate_timetable(user_content: str):
    """
    Uses the AI to convert a natural language request into a list of calendar events in JSON format,
    using the dedicated calendar prompt from content.py.
    """
    # --- THIS NOW USES YOUR calendar_prompt FUNCTION ---
    prompt = content.calendar_prompt(user_content)
    # ----------------------------------------------------
    try:
        print("-> [API Call] Generating timetable JSON using content.calendar_prompt...")
        response = client.models.generate_content(
            model=modeluse,
            contents=[prompt],
            config={"response_mime_type": "application/json"}
        )
        return json.loads(response.text)
    except Exception as e:
        print(f"-> An error occurred while generating the timetable: {e}")
        raise e

def upload_file_to_gemini(file_path: str):
    if not client: return None
    path = pathlib.Path(file_path)
    if not path.exists():
        print(f"-> File not found: {file_path}")
        return None
    try:
        print(f"-> Uploading document to File API: {file_path}")
        return client.files.upload(file=path)
    except Exception as e:
        print(f"-> An error occurred during document upload: {e}")
        return None

def get_page_content(url: str) -> str:
    try:
        print(f"-> Retrieving full content from: {url}")
        headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'}
        response = requests.get(url, headers=headers, timeout=10)
        response.raise_for_status()
        soup = BeautifulSoup(response.text, 'html.parser')
        for element in soup(['script', 'style', 'nav', 'footer', 'header']):
            element.decompose()
        text = soup.get_text(separator='\n', strip=True)
        return text
    except requests.RequestException as e:
        print(f"-> Error fetching URL {url}: {e}")
        return ""
    except Exception as e:
        print(f"-> Error parsing content: {e}")
        return ""

def search_web(query):
    params = {"engine": "google", "q": query, "api_key": os.getenv("SERPAPI_KEY")}
    try:
        search = GoogleSearch(params)
        results = search.get_dict()
        top_result = results.get("organic_results", [])[0]
        result_url = top_result.get("link")
        if not result_url: return {"error": "No valid URL found in search results."}
    except Exception as e:
        return {"error": f"An error occurred during the search phase: {e}"}
    
    full_content = get_page_content(result_url)
    if not full_content:
        return {"title": top_result.get("title"), "snippet": top_result.get("snippet"), "source_url": result_url, "full_content": "Could not retrieve full page content."}
    return {"title": top_result.get("title"), "snippet": top_result.get("snippet"), "source_url": result_url, "full_content": full_content[:8000]} # Increased context

@api_retry
def generate_search(content):
    if not content: content = "No Content"
    prompt = f"""Your task is to act as a search query expert. Transform a user's topic into a precise Google search query. Your response MUST be a single, valid JSON object like this: {{"search_query": "<Your generated search query here>"}}. USER'S TOPIC: "{content}" """
    try:
        print("-> [API Call] Generating search query...")
        response = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=[prompt],
            config={"response_mime_type": "application/json"}
        )
        return json.loads(response.text)
    except Exception as e:
        print(f"-> An error occurred while generating a search query: {e}")
        raise e

@api_retry
def generate(user_content: str, mode: str = "chat", history: list = [], search_prompt: str = None, file_asset=None) -> str:
    """
    Generates a response from the Gemini AI with automated retries, using the main prompt from content.py.
    """
    if not client: return json.dumps({"ai_response_text": "Gemini Client is not initialized."})
    
    real_world_context = None
    if mode == "reality_bridge" and search_prompt:
        real_world_context = search_web(search_prompt)

    formatted_history = "\n".join([f"{'AI' if t['role'] == 'model' else 'User'}: {t['parts'][0]}" for t in history if t.get('parts')])
    
    # --- THIS NOW USES YOUR main prompt FUNCTION ---
    ai_prompt = content.prompt(text=user_content, history=formatted_history, context=real_world_context, mode=mode)
    # -----------------------------------------------

    contents_to_send = [ai_prompt]
    if file_asset:
        print(f"-> Generating content with a file asset of type: {type(file_asset)}")
        contents_to_send.append(file_asset)

    try:
        print("-> [API Call] Generating main response...")
        response = client.models.generate_content(
            model=modeluse,
            contents=contents_to_send, 
            config={"response_mime_type": "application/json"},
        )
        return response.text
    except Exception as e:
        print(f"-> An error occurred while calling the Gemini API: {e}")
        raise e


if __name__ == "__main__":
    chat_history = []
    print("AI Tutor is ready. Commands: /reality, /debate, /file, /timetable")

    while True:
        user_input = input("YOU: ")

        if user_input.lower().strip() in ['exit', 'quit']:
            print("AI: Goodbye!")
            break

        mode = "chat"
        user_content = user_input.strip()
        search = None
        file_asset = None 

        try:
            # --- COMMAND PARSING ---
            if user_input.lower().strip().startswith('/reality '):
                mode = "reality_bridge"
                user_content = user_input.strip()[9:]
                search_dict = generate_search(user_content)
                if "error" in search_dict or not search_dict.get("search_query"):
                    print("AI: I had trouble creating a search query for that. Please try rephrasing.")
                    continue
                search = search_dict["search_query"]
            
            elif user_input.lower().strip().startswith('/debate '):
                mode = "debate"
                user_content = user_input.strip()[8:]
            
            elif user_input.lower().strip().startswith('/file '):
                mode = "file_query"
                command_parts = user_input.strip()[6:].split(maxsplit=1)
                if len(command_parts) < 2:
                    print("AI: Invalid command. Use: /file <file_path> <your prompt>")
                    continue
                file_path, user_content = command_parts[0], command_parts[1]
                file_asset = upload_file_to_gemini(file_path)
                if not file_asset:
                    print(f"AI: I could not upload or find the file at '{file_path}'.")
                    continue
            
            # --- REFACTORED TIMETABLE COMMAND ---
            elif user_input.lower().strip().startswith('/timetable '):
                user_content = user_input.strip()[11:]
                print(f"-> Generating timetable for: '{user_content}'")
                
                timetable_data = generate_timetable(user_content)

                if "error" in timetable_data or not timetable_data.get("events"):
                    print("AI: I had trouble creating a valid calendar schedule from your request.")
                    continue
                
                valid_events = [e for e in timetable_data.get("events", []) if e.get("start", {}).get("dateTime") and e.get("end", {}).get("dateTime")]
                if not valid_events:
                    print("AI: The formatted plan was missing key details (like start or end times).")
                    continue
                
                calendar_service = authenticate_google_calendar()
                if calendar_service and create_calendar_events(calendar_service, valid_events):
                    narration_text = "I have successfully added the following events to your Google Calendar:\n" + "\n".join([f"- {event.get('summary', 'Untitled')}" for event in valid_events])
                    print("AI:", narration_text)
                    chat_history.append({'role': 'user', 'parts': [user_input]})
                    chat_history.append({'role': 'model', 'parts': [narration_text]})
                else:
                    print("AI: I failed to add the generated schedule to your Google Calendar.")
                continue # Skip the normal chat response after handling the command
            
            # --- REGULAR CHAT RESPONSE ---
            response_json_string = generate(
                user_content, 
                mode=mode, 
                history=chat_history, 
                search_prompt=search, 
                file_asset=file_asset
            )

            if not response_json_string:
                ai_text = "Sorry, I received an empty response. Please try again."
            else:
                try:
                    # Clean the string to ensure it's a valid JSON object
                    start_index = response_json_string.find('{')
                    end_index = response_json_string.rfind('}') + 1
                    if start_index != -1 and end_index != 0:
                        clean_json_string = response_json_string[start_index:end_index]
                        data = json.loads(clean_json_string)
                        ai_text = data.get("ai_response_text", "Sorry, I couldn't format my response correctly.")
                    else:
                        ai_text = response_json_string # Fallback for non-JSON text
                except json.JSONDecodeError:
                    print("--- DEBUG: AI returned non-JSON response ---")
                    ai_text = response_json_string

            print("\nAI: ", ai_text, "\n")
            chat_history.append({'role': 'user', 'parts': [user_input]})
            chat_history.append({'role': 'model', 'parts': [ai_text]})

        except Exception as e:
            print(f"--- A CRITICAL ERROR OCCURRED: {e} ---")
            print("AI: I'm sorry, a critical error occurred. Please try your request again.")
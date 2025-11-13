# HEYA, do pip install google-genai if u havent already
# Setup a file, .env first!

from dotenv import load_dotenv
import os
from google import genai
from google.genai import types
from flask import Flask, request, render_template
import json
import content
from serpapi import GoogleSearch
import pathlib
import requests
from bs4 import BeautifulSoup
import datetime
from datetime import date
import os.path
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import BatchHttpRequest
from PIL import Image

app = Flask(__name__)
modeluse = "gemini-2.5-flash-preview-09-2025"

# ---setup

load_dotenv()
api_key_env = os.getenv("GEMINI_API_KEY")

SCOPES = ["https://www.googleapis.com/auth/calendar"]

client = genai.Client(api_key=api_key_env)

# ---setup

def authenticate_google_calendar():
    """
    Handles user authentication for the Google Calendar API and returns the service object.
    """
    creds = None
    if os.path.exists("token.json"):
        creds = Credentials.from_authorized_user_file("token.json", SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except Exception as e:
                print(f"-> Error refreshing token: {e}. Please re-authenticate.")
                creds = None # Force re-authentication
        if not creds: # This will run if creds are missing or refresh failed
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
    """
    Takes a list of event dictionaries and adds them to the primary calendar using a batch request.
    """
    if not service or not events_to_create:
        print("-> Invalid service object or no events to create.")
        return False
    
    def callback(request_id, response, exception):
        if exception:
            print(f"-> Error for request {request_id}: {exception}")
        else:
            print(f"-> Event created successfully: {response.get('summary')} ({response.get('htmlLink')})")

    batch = service.new_batch_http_request(callback=callback)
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

def format_text_to_json_events(text_schedule: str):
    """
    Takes a plain text schedule and uses the AI to convert it into the strict
    JSON format required by the Google Calendar API.
    """
    if not client:
        return {"error": "Gemini Model not initialized."}

    prompt = f"""
    You are a data formatting expert. Your sole purpose is to convert a natural language text schedule into a valid JSON object.

    - You MUST adhere strictly to the provided JSON structure and key names (`summary`, `description`, `start`, `end`, `dateTime`, `timeZone`).
    - Do not add, omit, or rename any keys.
    - The `dateTime` value must be in the ISO 8601 format (YYYY-MM-DDTHH:MM:SS).
    - If the text is ambiguous, make a reasonable assumption.
    - Your response MUST be ONLY the JSON object and nothing else.

    This is the required JSON structure:
    {{
      "events": [
        {{
          "summary": "Event Title",
          "description": "A brief description of the task.",
          "start": {{
            "dateTime": "YYYY-MM-DDTHH:MM:SS",
            "timeZone": "Asia/Kolkata"
          }},
          "end": {{
            "dateTime": "YYYY-MM-DDTHH:MM:SS",
            "timeZone": "Asia/Kolkata"
          }}
        }}
      ]
    }}

    ---
    TEXT SCHEDULE TO CONVERT:
    "{text_schedule}"
    ---
    """
    try:
        response = client.models.generate_content(
            model=modeluse,
            contents=[prompt],
            config={
                "response_mime_type": "application/json",
            }
        )
        return json.loads(response.text)
    
    except Exception as e:
        print(f"-> An error occurred during JSON formatting: {e}")
        return {"error": "Failed to format the schedule into valid JSON."}

def generate_timetable_text(user_content: str, history: list = []):
    """
    Uses the AI to generate a human-readable text schedule based on user's request and history.
    """
    if not client:
        return "Error: Gemini Model not initialized."

    formatted_history = "No previous conversation."
    if history:
        history_lines = [f"{'AI' if turn['role'] == 'model' else 'User'}: {turn['parts'][0]}" for turn in history if turn['parts']]
        formatted_history = "\n".join(history_lines)
    
    today = datetime.date.today().strftime('%Y-%m-%d')
    
    prompt = f"""
    You are an expert scheduling assistant. Your task is to create a detailed, human-readable weekly schedule based on the user's request and conversation history.

    - Take all user constraints into account (busy times, subjects they are weak in, etc.).
    - Use today's date, {today}, as a reference.
    - Create a clear, day-by-day plan.
    - Output the schedule as plain text. Do NOT use JSON.

    ---
    CONVERSATION HISTORY (for context):
    {formatted_history}
    ---
    USER'S NEWEST REQUEST: "{user_content}"
    ---
    """
    try:
        response = client.models.generate_content(
            model=modeluse,
            contents=[prompt],
            config={
                "response_mime_type": "application/json",
            }
        )
        return response.text
    except Exception as e:
        print(f"-> An error occurred while generating the text timetable: {e}")
        return "Error: Could not generate a schedule."

def generate_timetable(user_content: str, history: list = []):
    """
    Uses the AI to convert a natural language request into a list of calendar events in JSON format,

    """
    if not client:
        return {"error": "Gemini Model not initialized."}
    
    formatted_history = "No previous conversation."
    if history:
        history_lines = []
        for turn in history:
            role = "AI" if turn['role'] == 'model' else "User"
            text = turn['parts'][0] if turn['parts'] else ""
            history_lines.append(f"{role}: {text}")
        formatted_history = "\n".join(history_lines)
    
    today = datetime.date.today().strftime('%Y-%m-%d')
    
    prompt = f"""
    You are an expert scheduling assistant. Your task is to convert a user's newest request into a structured list of calendar events.
    You MUST take the entire conversation history into account to understand the user's constraints and preferences (e.g., if they said they are busy on a certain day).

    - Analyze the user's request to identify tasks, durations, deadlines, and preferred times.
    - Use the current date, {today}, as a reference.
    - Your response MUST be a single, valid JSON object. Do not include any text outside of the JSON.

    Use the following JSON structure:
    {{
      "events": [ ... ]
    }}

    ---
    CONVERSATION HISTORY (for context):
    {formatted_history}
    ---
    USER'S NEWEST REQUEST: "{user_content}"
    ---
    """

    try:
        response = client.models.generate_content(
            model=modeluse,
            contents=[prompt],
            config={
                "response_mime_type": "application/json",
            }
        )

        return json.loads(response.text)
    except Exception as e:
        print(f"-> An error occurred while generating the timetable: {e}")
        return {"error": "Failed to generate a valid timetable from the AI."}

def upload_file_to_gemini(file_path: str):
    if not client: return None
    path = pathlib.Path(file_path)
    if not path.exists(): return None
    try:
        print(f"-> Uploading document to File API: {file_path}")
        return client.files.upload(file=path)
    except Exception as e:
        print(f"-> An error occurred during document upload: {e}")
        return None


def get_page_content(url: str) -> str:
    """
    Takes a URL, returns all the stuff inside it
    """
    try:
        print(f"-> Retrieving full content from: {url}")
        headers = { # Pretend to be a browser 
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'
        }
        response = requests.get(url, headers=headers, timeout=10)
        
        response.raise_for_status()

        soup = BeautifulSoup(response.text, 'html.parser')
        
        
        for script_or_style in soup(['script', 'style']):
            script_or_style.decompose()

        text = soup.get_text()
        lines = (line.strip() for line in text.splitlines())
        chunks = (phrase.strip() for line in lines for phrase in line.split("  "))
        clean_text = '\n'.join(chunk for chunk in chunks if chunk)
        
        return clean_text

    except requests.RequestException as e:
        print(f"-> Error fetching URL {url}: {e}")
        return None
    except Exception as e:
        print(f"-> Error parsing content: {e}")
        return None
    

def search_web(query):
    params={
        "engine": "google",
        "q": query,
        "api_key": os.getenv("SERPAPI_KEY")
    }

    try:
        search=GoogleSearch(params)
        results = search.get_dict()
        top_result = results.get("organic_results", [])[0]
        result_url = top_result.get("link")
        
        if not result_url:
            return {"error": "No valid URL found in search results."}
            
    except Exception as e:
        return {"error": f"An error occurred during the search phase: {e}"}
    
    full_content = get_page_content(result_url)
    
    if not full_content:
        return {
            "title": top_result.get("title"),
            "snippet": top_result.get("snippet"),
            "source_url": result_url,
            "full_content": "Could not retrieve full page content. Using snippet as fallback."
        }

    return {
        "title": top_result.get("title"),
        "snippet": top_result.get("snippet"), # The original snippet is still useful for a quick summary
        "source_url": result_url,
        "full_content": full_content[:4000] # Truncate to a reasonable length for the AI context window
    }

#old generate i used
# def generate(user_content,mode="None",history="No History"):
#     if user_content is None:
#         user_content = "The User Has Entered No Content"
#     client = genai.Client(api_key=api_key_env)
#     conversation_history = chat_history + [{'role': 'user', 'parts': [user_content]}]
#     ai_prompt = content.prompt(user_content,history=conversation_history)
# 
# 
#     response = client.models.generate_content(
# 
# 
#         model=modeluse,
#         contents=ai_prompt,
#         config={
#             "response_mime_type": "application/json", #only output json
#         },
#     )

def generate_assessment(topic: str, history: list = []):
    if not client:
        return {"error": "Gemini Model not initialized."}

    formatted_history = "\n".join([f"{t['role']}: {t['parts'][0]}" for t in history if t.get('parts')])

    prompt = f"""
    You are an expert academic assessment generator. Your task is to create a quiz based on the user's request and the conversation history.
    - The quiz MUST consist of exactly 3 multiple-choice questions (MCQs).
    - Each question MUST have exactly 4 options.
    - Your response MUST be a single, valid JSON object and nothing else.
    - The 'correct_option_index' is the 0-based index (0, 1, 2, or 3) of the correct answer.

    Use the following JSON structure:
    {{
      "quiz": [
        {{
          "question": "The question text.",
          "options": ["Option A", "Option B", "Option C", "Option D"],
          "correct_option_index": 0
        }}
      ]
    }}
    ---
    TOPIC/REQUEST: "{topic}"
    ---
    RECENT CONVERSATION HISTORY (for context):
    {formatted_history}
    ---
    """
    try:
        response = client.models.generate_content(
            model=modeluse,
            contents=[prompt],
            config={
                "response_mime_type": "application/json",
            }
        )
        return json.loads(response.text)
    except Exception as e:
        print(f"-> Error generating assessment: {e}")
        return {"error": "Failed to generate quiz."}

def generate_search(content):
    if content is None:
        content = "No Content"
    prompt=f"""Your task is to act as a search query expert.
    You will transform a user's topic into a precise, effective Google search query.

    - DO NOT add any explanation, commentary, or filler text.
    - Your response MUST be a single, valid JSON object.

    Use the following JSON structure:

    {{
      "search_query": "<Your generated search query here>"
    }}

    ---
    USER'S TOPIC: "{content}"
    ---
    """

    client = genai.Client(api_key=api_key_env)

    try:
        response = client.models.generate_content(
            model="gemini-2.0-flash",
            contents=prompt,
            config={
                "response_mime_type": "application/json"
            }
        )

        json_string = response.text
        print(json_string)
        return json.loads(json_string)
     
    except Exception as e:
        print(f"-> An error occurred while calling the Gemini API: {e}")
        error_message = {"ai_response_text": "Sorry, I encountered an error while generating a response."}
        return json.dumps(error_message)

def generate(user_content: str, mode: str = "chat", history: list = [], search_prompt: str = None, file_asset=None) -> str:
    """
    Generates a response from the Gemini AI.
    It now accepts a generic 'file_asset', which can be an image object OR a File API object.
    """
    if not client: return json.dumps({"ai_response_text": "Gemini Client is not initialized."})
    
    real_world_context = None
    if mode == "reality_bridge" and search_prompt:
        real_world_context = search_web(search_prompt)

    formatted_history = "\n".join([f"{'AI' if t['role'] == 'model' else 'User'}: {t['parts'][0]}" for t in history if t.get('parts')])
    
    ai_prompt = content.prompt(
        text=user_content,
        history=formatted_history, 
        context=real_world_context,
        mode=mode
    )

    contents_to_send = [ai_prompt]
    if file_asset:
        print(f"-> Generating content with a file asset of type: {type(file_asset)}")
        contents_to_send.append(file_asset)

    try:
        response = client.models.generate_content(
            model=modeluse,
            contents=contents_to_send, 
            config={"response_mime_type": "application/json"},
        )
        return response.text
    
    except Exception as e:
        print(f"-> An error occurred while calling the Gemini API: {e}")
        return json.dumps({"ai_response_text": "Sorry, an error occurred during generation."})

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
        uploaded_file = None 

        if user_input.lower().strip().startswith('/reality '):
            mode = "reality_bridge"
            user_content = user_input.strip()[9:]
            search_dict = generate_search(user_content)
            if "error" in search_dict or not search_dict.get("search_query"):
                print("AI: I had trouble creating a search query for that. Please try rephrasing.")
                print(search_dict)
                continue
            search = search_dict["search_query"]

        elif user_input.lower().strip().startswith('/debate '):
            mode = "debate"
            user_content = user_input.strip()[8:]
        
        elif user_input.lower().strip().startswith('/file '):
            mode = "file_query"
            command_parts = user_input.strip()[6:].split(maxsplit=1)
            
            if len(command_parts) < 2:
                print("AI: Invalid command. Use the format: /file <file_path> <your prompt>")
                continue

            file_path = command_parts[0]
            user_content = command_parts[1]
            
            uploaded_file = upload_file_to_gemini(file_path)

            if not uploaded_file:
                continue
        
        elif user_input.lower().strip().startswith('/timetable '):
            user_content = user_input.strip()[11:]
            print(f"-> Generating timetable for: '{user_content}'")

            print("-> Step 1: Generating a human-readable plan...")
            text_plan = generate_timetable_text(user_content, history=chat_history)

            if "Error:" in text_plan:
                print(f"AI: I had trouble creating a plan. Details: {text_plan}")
                continue
            
            print("--- AI Generated Text Plan ---")
            print(text_plan)
            print("----------------------------")

            print("-> Step 2: Formatting the plan into structured JSON...")
            timetable_data = format_text_to_json_events(text_plan)

            if "error" in timetable_data or not timetable_data.get("events"):
                print("AI: I created a plan, but had trouble formatting it for your calendar.")
                continue
            
            events_to_create = timetable_data.get("events", [])

            valid_events = [event for event in events_to_create if event.get("start", {}).get("dateTime") and event.get("end", {}).get("dateTime")]

            if not valid_events:
                print("AI: The formatted plan was missing key details (like start or end times).")
                continue
            
            calendar_service = authenticate_google_calendar()

            if calendar_service:
                success = create_calendar_events(calendar_service, valid_events)
                if success:
                    print("AI: I've updated your Google Calendar with the new schedule.")
                    # Your self-narration logic here
                    event_summaries = [f"- {event.get('summary', 'Untitled Event')}" for event in valid_events]
                    narration_text = "I have successfully added the following events to your Google Calendar:\n" + "\n".join(event_summaries)
                    chat_history.append({'role': 'user', 'parts': [user_input]})
                    chat_history.append({'role': 'model', 'parts': [narration_text]})
                else:
                    print("AI: I failed to add the generated schedule to your calendar.")
            else:
                print("AI: I could not connect to your Google Calendar.")

            continue


        response_json_string = generate(
            user_content, 
            mode=mode, 
            history=chat_history, 
            search_prompt=search, 
            file_asset=uploaded_file
        )

        try:
            start_index = response_json_string.find('{')
            end_index = response_json_string.rfind('}') + 1
            if start_index != -1 and end_index != 0:
                clean_json_string = response_json_string[start_index:end_index]
                data = json.loads(clean_json_string)
                ai_text = data.get("ai_response_text", "Sorry, I couldn't format my response correctly.")
            else:
                raise json.JSONDecodeError("No JSON object found", response_json_string, 0)
        except json.JSONDecodeError:
            print("--- DEBUG: AI returned non-JSON response ---")
            ai_text = response_json_string

        print("\nAI: ", ai_text, "\n")

        chat_history.append({'role': 'user', 'parts': [user_input]})
        chat_history.append({'role': 'model', 'parts': [ai_text]})
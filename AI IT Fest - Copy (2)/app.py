# app.py
import os
import json
import logging
from flask import (
    Flask, request, render_template, jsonify, session, Blueprint
)
from werkzeug.utils import secure_filename
from werkzeug.exceptions import InternalServerError
from PIL import Image  

import func

class Config:
    SECRET_KEY = os.environ.get('SECRET_KEY', 'a-strong-dev-secret-key')
    UPLOAD_FOLDER = 'uploads'
    # Define which file extensions are images
    IMAGE_EXTENSIONS = {'.png', '.jpg', '.jpeg', '.webp', '.gif'}
    if not os.path.exists(UPLOAD_FOLDER):
        os.makedirs(UPLOAD_FOLDER)

main_bp = Blueprint('main', __name__)
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

@main_bp.route('/')
def index():
    if 'chat_history' not in session:
        session['chat_history'] = []
    return render_template('index.html', chat_history=session['chat_history'])


@main_bp.route('/chat', methods=['POST'])
def chat():
    try:
        chat_history = session.get('chat_history', [])
        user_input = request.form.get('message', '').strip()
        file = request.files.get('file')

        if not user_input:
            return jsonify({"error": "Message cannot be empty."}), 400

        mode = "chat"
        user_content = user_input
        search_prompt = None
        file_asset = None 
        final_ai_response = None

        if file and file.filename != '':
            filename = secure_filename(file.filename)
            file_path = os.path.join(Config.UPLOAD_FOLDER, filename)
            file_ext = os.path.splitext(filename)[1].lower()
            file.save(file_path)
            logging.info(f"File '{filename}' saved temporarily.")
            
            if file_ext in Config.IMAGE_EXTENSIONS:
                logging.info("Image file detected. Loading with Pillow.")
                with Image.open(file_path) as img:
                    file_asset = img.copy()
            else:
                logging.info("Document file detected. Uploading with File API.")
                file_asset = func.upload_file_to_gemini(file_path)
            
            os.remove(file_path) 
            
            if not file_asset:
                final_ai_response = "AI: I received the file, but an error occurred during processing."

        if user_input.lower().startswith('/reality '):
            mode = "reality_bridge"
            user_content = user_input[9:]
            search_dict = func.generate_search(user_content)
            if "error" in search_dict or not search_dict.get("search_query"):
                final_ai_response = "AI: I had trouble creating a search query."
            else:                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        
                search_prompt = search_dict["search_query"]
        elif user_input.lower().startswith('/debate '):
            mode = "debate"
            user_content = user_input[8:]
        elif user_input.lower().startswith('/file '):
            mode = "file_query"
            user_content = user_input[6:]
            if not file_asset and not final_ai_response:
                 final_ai_response = "AI: You used the /file command but did not attach a file."
        elif user_input.lower().startswith('/timetable '):
            user_content = user_input[11:]
            text_plan = func.generate_timetable_text(user_content, chat_history)
            if "Error:" in text_plan:
                final_ai_response = f"AI: Error creating a plan: {text_plan}"
            else:
                timetable_data = func.format_text_to_json_events(text_plan)
                if "error" in timetable_data or not timetable_data.get("events"):
                    final_ai_response = "AI: I created a plan but failed to format it for the calendar."
                else:
                    events = [e for e in timetable_data.get("events", []) if e.get("start", {}).get("dateTime")]
                    if not events:
                        final_ai_response = "AI: The plan was missing key details like start times."
                    else:
                        service = func.authenticate_google_calendar()
                        if service and func.create_calendar_events(service, events):
                            summaries = "\n".join([f"- {e.get('summary', 'Untitled')}" for e in events])
                            final_ai_response = f"I've added the following to your Google Calendar:\n{summaries}"
                        else:
                            final_ai_response = "AI: Could not connect to or update your Google Calendar."


        # --- Main Generation Call ---
        if final_ai_response is None:
            response_json_string = func.generate(
                user_content=user_content, 
                mode=mode, 
                history=chat_history, 
                search_prompt=search_prompt, 
                file_asset=file_asset  # Pass the generic file_asset
            )
            try:
                start, end = response_json_string.find('{'), response_json_string.rfind('}') + 1
                if start != -1 and end > start:
                    final_ai_response = json.loads(response_json_string[start:end]).get("ai_response_text", "Sorry, I couldn't format my response.")
                else:
                    final_ai_response = response_json_string
            except json.JSONDecodeError:
                final_ai_response = response_json_string

        # Update history and return
        chat_history.append({'role': 'user', 'parts': [user_input]})
        chat_history.append({'role': 'model', 'parts': [final_ai_response]})
        session['chat_history'] = chat_history
        
        return jsonify({"response": final_ai_response})

    except Exception as e:
        logging.error(f"An unhandled exception occurred: {e}", exc_info=True)
        raise InternalServerError("An unexpected server error occurred.")

def create_app():
    app = Flask(__name__)
    app.config.from_object(Config)
    app.register_blueprint(main_bp)

    @app.errorhandler(InternalServerError)
    def handle_internal_server_error(e):
        return jsonify({
            "error": "Internal Server Error",
            "message": "An unexpected error occurred on the server."
        }), 500
    return app

if __name__ == '__main__':
    app = create_app()
    app.run(debug=True)
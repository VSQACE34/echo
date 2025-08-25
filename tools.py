from livekit.agents import function_tool, RunContext
from langchain_community.tools import DuckDuckGoSearchRun
import os, asyncio, requests, logging, smtplib, platform, subprocess, ctypes, ast, re, json, urllib.parse, psutil
from email.mime.multipart import MIMEMultipart  
from email.mime.text import MIMEText
from typing import Optional
import google.generativeai as genai

@function_tool()
async def search_browser(
    context: RunContext,  # type: ignore
    query: str,
    site: str = "google"  # Can be "google" or "youtube"
) -> str:
    """
    Open Google Chrome and perform a search on Google or YouTube based on the query.
    For YouTube searches, fetches and plays the first video result.
    If Chrome is already running, opens in a new tab; otherwise, in a new window.
    For subsequent YouTube videos, opens in a new tab (same tab control requires advanced setup like Selenium).
    
    Args:
        query: The search query (e.g., 'latest AI news' or a YouTube video ID/URL).
        site: The site to search on ('google' or 'youtube', default: 'google').
    """
    try:
        # Normalize site
        site = site.lower()
        if site not in ["google", "youtube"]:
            return "Invalid site specified. Use 'google' or 'youtube'."
        
        # Build the URL
        if site == "google":
            url = f"https://www.google.com/search?q={urllib.parse.quote(query)}"
        elif site == "youtube":
            if "youtube.com/watch?v=" in query or "youtu.be/" in query:
                # Direct video URL
                url = query if query.startswith("http") else f"https://www.youtube.com/watch?v={query}"
            else:
                # Search and get first video URL
                search_url = f"https://www.youtube.com/results?search_query={urllib.parse.quote(query)}"
                headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'}
                response = requests.get(search_url, headers=headers)
                if response.status_code != 200:
                    return f"Failed to fetch YouTube search results: {response.status_code}"
                
                # Extract first video ID using regex
                match = re.search(r'/watch\?v=([a-zA-Z0-9_-]{11})', response.text)
                if not match:
                    return "No video found in YouTube search results."
                
                video_id = match.group(1)
                url = f"https://www.youtube.com/watch?v={video_id}"
        
        # Find Chrome path (reuse logic from open_app)
        app_name = "chrome.exe" if platform.system() == "Windows" else "google-chrome"
        normalized_name = app_name.lower().replace(" ", "").replace(".exe", "")
        
        # Load preferences
        pref_file = 'app_preferences.json'
        if os.path.exists(pref_file):
            with open(pref_file, 'r', encoding='utf-8') as f:
                preferences = json.load(f)
        else:
            preferences = {}
        
        if normalized_name in preferences:
            chrome_path = preferences[normalized_name]['path']
            run_as_admin = preferences[normalized_name]['admin']
            logging.info(f"Using logged Chrome path: {chrome_path} (admin: {run_as_admin})")
        else:
            # Search in exe_files.txt
            exe_list_path = 'exe_files.txt'
            if not os.path.exists(exe_list_path):
                return f"Could not find exe_files.txt. Please generate it first."
            
            with open(exe_list_path, 'r', encoding='utf-8') as f:
                exe_paths = [line.strip() for line in f.readlines() if line.strip()]
            
            matching_paths = [
                path for path in exe_paths 
                if os.path.basename(path).lower().replace(" ", "").replace(".exe", "") == normalized_name
            ]
            
            if not matching_paths:
                return f"No Chrome executable found. Ensure 'chrome.exe' is in exe_files.txt."
            
            if len(matching_paths) > 1:
                return f"Multiple Chrome matches found. Please specify precisely."
            
            chrome_path = matching_paths[0]
            run_as_admin = False  # Default for Chrome
        
        # Check if Chrome is running
        is_chrome_running = any('chrome.exe' in p.name().lower() for p in psutil.process_iter(['name']))
        
        # Prepare command
        if is_chrome_running:
            command = [chrome_path, url]  # Opens in new tab if running
        else:
            command = [chrome_path, '--new-window', url]
        
        # Open with admin if needed (rare for Chrome)
        system = platform.system()
        if system != "Windows":
            return f"This function is optimized for Windows. For {system}, use platform-specific browser launch."
        
        if run_as_admin:
            try:
                res = ctypes.windll.shell32.ShellExecuteW(None, "runas", chrome_path, ' '.join(command[1:]), None, 1)
                if res <= 32:
                    return f"Failed to open Chrome as admin (error: {res})."
            except Exception as e:
                return f"Error opening Chrome as admin: {str(e)}"
        else:
            try:
                subprocess.Popen(command)
            except Exception as e:
                return f"Error opening Chrome: {str(e)}"
        
        # Log preference if successful
        preferences[normalized_name] = {'path': chrome_path, 'admin': run_as_admin}
        with open(pref_file, 'w', encoding='utf-8') as f:
            json.dump(preferences, f, indent=4)
        
        logging.info(f"Opened {site} for '{query}' in Chrome at {url} (running: {is_chrome_running})")
        return f"Successfully opened {site.capitalize()} in Chrome with query '{query}'{' (new tab)' if is_chrome_running else ' (new window)'}."
    
    except Exception as e:
        logging.error(f"Error in search_browser: {e}")
        return f"An error occurred: {str(e)}"
        
@function_tool()
async def generate_code_template(
    context: RunContext,  # type: ignore
    requirement: str,
    project_name: str,
    tech_stack: Optional[str] = None
) -> str:
    """
    Generate a code template based on the user's requirement using Gemini AI.
    Creates a new folder with the specified project_name and populates it with the generated files.
    
    Args:
        requirement: Detailed description of the code template needed (e.g., 'A simple Node.js backend API with Express for user authentication').
        project_name: Name of the folder to create for the project (e.g., 'my-api-project').
        tech_stack: Optional technology stack to use (e.g., 'python', 'react', 'node.js'). If provided, guides the generation.
    """
    try:
        # Get Gemini API key from environment
        api_key = os.getenv("GOOGLE_API_KEY")
        if not api_key:
            logging.error("GOOGLE_API_KEY not found in environment variables")
            return "Gemini API key not configured. Please set GOOGLE_API_KEY in your environment variables."
        
        genai.configure(api_key=api_key)
        
        # Use a suitable model with safety settings to avoid blocks
        model = genai.GenerativeModel(
            'gemini-1.5-flash',  # Switch to flash for reliability
            safety_settings={'HARASSMENT': 'BLOCK_NONE', 'HATE': 'BLOCK_NONE', 'SEXUAL': 'BLOCK_NONE', 'DANGEROUS': 'BLOCK_NONE'}
        )
        
        # Craft the prompt for Gemini (enhanced for robustness)
        tech_prompt = f"Use the following tech stack: {tech_stack}. " if tech_stack else ""
        prompt = f"""
Always respond with valid JSON, even if no files are generated: {{'files': []}}.
{tech_prompt}Based on the following requirement, generate a complete code template for the specified technologies or languages.
Requirement: {requirement}

Output strictly in JSON format. The JSON should have a single key 'files' which is an array of objects.
Each object must have:
- 'path': the relative file path (e.g., 'index.html', 'src/app.py', 'README.md')
- 'content': the full content of the file as a string.

Do not include any other keys or explanations. Ensure the output is valid JSON.
Examples of supported areas: front-end (HTML, CSS, JS), back-end (Node.js), API dev, SQL, Python, R, Markdown/TXT, Android (Java/Kotlin).
If the requirement involves multiple files or folders, use nested paths accordingly.
"""
        
        # Generate content asynchronously (with retry on failure)
        for attempt in range(2):  # Retry once
            try:
                response = await model.generate_content_async(prompt)
                if not response.text.strip():  # Check for empty
                    logging.warning(f"Empty response from Gemini on attempt {attempt+1}")
                    if attempt == 1:
                        return "Gemini returned an empty response. Try simplifying the requirement or check quotas."
                    await asyncio.sleep(2)  # Wait before retry
                    continue
                
                # Log raw response for debug
                logging.info(f"Raw Gemini response: {response.text[:500]}...")  # Truncate for logs
                
                # Clean the response
                cleaned_text = re.sub(r'^```json\s*', '', response.text, flags=re.MULTILINE)
                cleaned_text = re.sub(r'\s*```$', '', cleaned_text, flags=re.MULTILINE)
                cleaned_text = re.sub(r'--------\]\]', '', cleaned_text)
                cleaned_text = cleaned_text.strip()
                
                # Parse using ast.literal_eval to handle single/double quotes
                data = ast.literal_eval(cleaned_text)
                if not isinstance(data, dict) or 'files' not in data or not isinstance(data['files'], list):
                    raise ValueError("Invalid structure from Gemini")
                break  # Success, exit retry loop
            except (SyntaxError, ValueError) as parse_err:
                logging.error(f"Parse error: {parse_err}. Raw response: {response.text if 'response' in locals() else 'None'}")
                if attempt == 1:
                    return f"Failed to parse response from Gemini: {str(parse_err)}. Raw response: {response.text[:500] if 'response' in locals() else 'None'}..."
                await asyncio.sleep(2)
        
        # Create the project folder
        os.makedirs(project_name, exist_ok=True)
        
        # Write each file
        created_files = []
        for file_info in data['files']:
            if not isinstance(file_info, dict) or 'path' not in file_info or 'content' not in file_info:
                continue  # Skip invalid entries
            
            file_path = os.path.join(project_name, file_info['path'])
            os.makedirs(os.path.dirname(file_path), exist_ok=True)  # Create subdirs if needed
            
            with open(file_path, 'w', encoding='utf-8') as f:
                f.write(file_info['content'])
            
            created_files.append(file_info['path'])
        
        logging.info(f"Generated template for {project_name}: {created_files}")
        return f"Successfully generated code template in folder '{project_name}'. Files created: {', '.join(created_files)}"
    
    except Exception as e:
        logging.error(f"Error generating code template: {e}")
        return f"An error occurred while generating the code template: {str(e)}"
    
@function_tool()
async def open_app(
    context: RunContext,  # type: ignore
    app_name: str,
    run_as_admin: bool = False
) -> str:
    """
    Open a specified application or game by first checking logged preferences, then searching for its .exe path in exe_files.txt if not found.
    Remembers the path and admin setting for future use to make repeated opens smarter.
    
    Args:
        app_name: Name of the app (e.g., 'Prototype 2' or 'prototype2.exe')
        run_as_admin: If True, attempt to run the app with elevated privileges (default: False). This can override logged settings if needed.
    """
    try:
        # Normalize the app_name for matching and logging (lowercase, no spaces)
        normalized_name = app_name.lower().replace(" ", "").replace(".exe", "")
        
        # Load preferences from JSON file if exists
        pref_file = 'app_preferences.json'
        if os.path.exists(pref_file):
            with open(pref_file, 'r', encoding='utf-8') as f:
                preferences = json.load(f)
        else:
            preferences = {}
        
        # Check if we have a logged preference for this app
        if normalized_name in preferences:
            app_path = preferences[normalized_name]['path']
            # Use logged admin if True, or override with param if param is True
            run_as_admin = preferences[normalized_name]['admin'] or run_as_admin
            logging.info(f"Using logged path for {app_name}: {app_path} (admin: {run_as_admin})")
        else:
            # No log, load the list of .exe paths from the txt file
            exe_list_path = 'exe_files.txt'
            if not os.path.exists(exe_list_path):
                logging.error(f"{exe_list_path} not found")
                return f"Could not find the list of .exe files. Please generate '{exe_list_path}' first."
            
            with open(exe_list_path, 'r', encoding='utf-8') as f:
                exe_paths = [line.strip() for line in f.readlines() if line.strip()]
            
            # Search for matching .exe (normalize basename: lowercase, no spaces, no .exe)
            matching_paths = [
                path for path in exe_paths 
                if os.path.basename(path).lower().replace(" ", "").replace(".exe", "") == normalized_name
            ]
            
            if not matching_paths:
                logging.error(f"No matching .exe found for {app_name}")
                return f"No .exe file found matching '{app_name}'."
            
            if len(matching_paths) > 1:
                logging.warning(f"Multiple matches for {app_name}: {matching_paths}")
                return f"Multiple .exe files match '{app_name}'. Please specify more precisely. Matches: {', '.join(matching_paths)}"
            
            # Use the first (and only) matching path
            app_path = matching_paths[0]
        
        # Open the app based on platform
        system = platform.system()
        if system != "Windows":
            return f"Elevated privileges are primarily for Windows. For {system}, use platform-specific methods like sudo."
        
        if run_as_admin:
            # Use ShellExecute to run as admin
            try:
                res = ctypes.windll.shell32.ShellExecuteW(None, "runas", app_path, None, None, 1)
                if res > 32:
                    logging.info(f"Opened {app_name} at {app_path} with admin privileges")
                    opened_successfully = True
                else:
                    opened_successfully = False
                    return f"Failed to open {app_name} with admin privileges (error code: {res})."
            except Exception as e:
                logging.error(f"Error opening {app_name} as admin: {e}")
                return f"Error opening {app_name} as admin: {str(e)}"
        else:
            # Normal launch
            try:
                subprocess.Popen(app_path)
                logging.info(f"Opened app: {app_name} at {app_path}")
                opened_successfully = True
            except Exception as e:
                logging.error(f"Error opening {app_name}: {e}")
                return f"An error occurred while opening {app_name}: {str(e)}"
        
        # If opened successfully, log or update the preference
        if 'opened_successfully' in locals() and opened_successfully:
            preferences[normalized_name] = {'path': app_path, 'admin': run_as_admin}
            with open(pref_file, 'w', encoding='utf-8') as f:
                json.dump(preferences, f, indent=4)
            return f"Successfully opened {app_name} at {app_path}{' with admin privileges' if run_as_admin else ''}."
        
        return f"Opened {app_name}, but could not confirm success."
    except Exception as e:
        logging.error(f"Error opening {app_name}: {e}")
        return f"An error occurred while opening {app_name}: {str(e)}"


@function_tool()
async def get_weather(
    context: RunContext,  # type: ignore
    city: str) -> str:
    """
    Get the current weather for a given city.
    """
    try:
        response = requests.get(
            f"https://wttr.in/{city}?format=3")
        if response.status_code == 200:
            logging.info(f"Weather for {city}: {response.text.strip()}")
            return response.text.strip()   
        else:
            logging.error(f"Failed to get weather for {city}: {response.status_code}")
            return f"Could not retrieve weather for {city}."
    except Exception as e:
        logging.error(f"Error retrieving weather for {city}: {e}")
        return f"An error occurred while retrieving weather for {city}." 

@function_tool()
async def search_web(
    context: RunContext,  # type: ignore
    query: str) -> str:
    """
    Search the web using DuckDuckGo.
    """
    try:
        results = DuckDuckGoSearchRun().run(tool_input=query)
        logging.info(f"Search results for '{query}': {results}")
        return results
    except Exception as e:
        logging.error(f"Error searching the web for '{query}': {e}")
        return f"An error occurred while searching the web for '{query}'."    

@function_tool()    
async def send_email(
    context: RunContext,  # type: ignore
    to_email: str,
    subject: str,
    message: str,
    cc_email: Optional[str] = None
) -> str:
    """
    Send an email through Gmail.
    
    Args:
        to_email: Recipient email address
        subject: Email subject line
        message: Email body content
        cc_email: Optional CC email address
    """
    try:
        # Gmail SMTP configuration
        smtp_server = "smtp.gmail.com"
        smtp_port = 587
        
        # Get credentials from environment variables
        gmail_user = os.getenv("GMAIL_USER")
        gmail_password = os.getenv("GMAIL_APP_PASSWORD")  # Use App Password, not regular password
        
        if not gmail_user or not gmail_password:
            logging.error("Gmail credentials not found in environment variables")
            return "Email sending failed: Gmail credentials not configured."
        
        # Create message
        msg = MIMEMultipart()
        msg['From'] = gmail_user
        msg['To'] = to_email
        msg['Subject'] = subject
        
        # Add CC if provided
        recipients = [to_email]
        if cc_email:
            msg['Cc'] = cc_email
            recipients.append(cc_email)
        
        # Attach message body
        msg.attach(MIMEText(message, 'plain'))
        
        # Connect to Gmail SMTP server
        server = smtplib.SMTP(smtp_server, smtp_port)
        server.starttls()  # Enable TLS encryption
        server.login(gmail_user, gmail_password)
        
        # Send email
        text = msg.as_string()
        server.sendmail(gmail_user, recipients, text)
        server.quit()
        
        logging.info(f"Email sent successfully to {to_email}")
        return f"Email sent successfully to {to_email}"
        
    except smtplib.SMTPAuthenticationError:
        logging.error("Gmail authentication failed")
        return "Email sending failed: Authentication error. Please check your Gmail credentials."
    except smtplib.SMTPException as e:
        logging.error(f"SMTP error occurred: {e}")
        return f"Email sending failed: SMTP error - {str(e)}"
    except Exception as e:
        logging.error(f"Error sending email: {e}")
        return f"An error occurred while sending email: {str(e)}"
    

_shutdown_task: Optional[asyncio.Task] = None  # module-level handle

async def _do_shutdown(delay: float, context: RunContext):  # type: ignore
    try:
        await asyncio.sleep(max(0.0, delay))
        # Try to gracefully disconnect LiveKit room if available
        room = getattr(context, "room", None)
        if room:
            try:
                await room.disconnect()
            except Exception as e:
                logging.warning(f"room.disconnect failed: {e}")
    finally:
        # Hard exit to make sure everything stops
        os._exit(0)

@function_tool()
async def schedule_quit(
    context: RunContext,  # type: ignore
    delay_seconds: float = 5.0
) -> str:
    """
    Schedule the session to quit or close the chat or goodbye when the user wants to end the session
    """
    global _shutdown_task
    if _shutdown_task and not _shutdown_task.done():
        _shutdown_task.cancel()
    _shutdown_task = asyncio.create_task(_do_shutdown(delay_seconds, context))
    return f"Quitting in {delay_seconds:.1f} seconds…"

@function_tool()
async def cancel_quit(context: RunContext) -> str:  # type: ignore
    """
    Cancel a scheduled quit (if any).
    """
    global _shutdown_task
    if _shutdown_task and not _shutdown_task.done():
        _shutdown_task.cancel()
        _shutdown_task = None
        return "Quit canceled."
    return "No quit was scheduled."
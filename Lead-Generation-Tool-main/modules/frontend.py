import streamlit as st
import pandas as pd
import time
import queue
import threading
import os
import yaml
from yaml import SafeLoader
from pathlib import Path
import streamlit_authenticator as stauth
from concurrent.futures import ThreadPoolExecutor, as_completed

# --- MODULE IMPORTS ---
try:
    from .scrapinghandler import ScrapingHandler
    from .leadExtractor import LeadExtractor
    from .database_manager import DatabaseManager
    from .keywordmodule import keywordmodule
    from .leadgenerationtool import LeadGenerationTool
    from .LeadValidator import LeadValidator
    from .shared_log import log_status, LOG_QUEUE
except (ImportError, ValueError):
    import sys
    project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if project_root not in sys.path:
        sys.path.insert(0, project_root)
    from modules.scrapinghandler import ScrapingHandler
    from modules.leadExtractor import LeadExtractor
    from modules.database_manager import DatabaseManager
    from modules.keywordmodule import keywordmodule
    from modules.leadgenerationtool import LeadGenerationTool
    from modules.LeadValidator import LeadValidator
    from modules.shared_log import log_status, LOG_QUEUE

# --- PAGE CONFIGURATION ---
st.set_page_config(
    page_title="GAP Lead Gen",
    layout="wide",
    initial_sidebar_state="expanded"
)

# --- HIDE STREAMLIT BRANDING (SAFE MODE) ---
hide_streamlit_style = """
<style>
    /* 1. Hide the Deploy Button */
    .stAppDeployButton {display: none !important;}

    /* 2. Hide the Top-Right Menu (Hamburger) */
    #MainMenu {display: none !important;}
    [data-testid="stHeaderActionElements"] {display: none !important;}

    /* 3. Hide the Footer */
    footer {visibility: hidden !important;}
</style>
"""
st.markdown(hide_streamlit_style, unsafe_allow_html=True)

# --- CONFIG & AUTH ---
ROOT_DIR = Path(__file__).resolve().parents[1]
with open(ROOT_DIR / 'credentials.yaml') as file:
    config = yaml.load(file, Loader=SafeLoader)

# --- INITIALIZE SESSION STATE ---
if 'is_logged_in' not in st.session_state:
    st.session_state['is_logged_in'] = False
if 'max_visits' not in st.session_state:
    st.session_state['max_visits'] = 3
if 'max_depth' not in st.session_state:
    st.session_state['max_depth'] = 2
if 'max_seed_urls' not in st.session_state:
    st.session_state['max_seed_urls'] = 10
if 'max_concurrent_workers' not in st.session_state:
    st.session_state['max_concurrent_workers'] = 5
if 'execution_status' not in st.session_state:
    st.session_state.update({'results': None, 'execution_status': "Ready", 'process_log': [], 'scraping_thread': None})

# --- HELPER FUNCTIONS ---
def update_frontend_log():
    log_messages = []
    while not LOG_QUEUE.empty():
        try:
            log_messages.append(LOG_QUEUE.get_nowait())
        except:
            break
    if log_messages:
        if 'process_log' not in st.session_state:
            st.session_state['process_log'] = []
        st.session_state['process_log'].extend(log_messages)

@st.cache_resource
def initialize_storage():
    return DatabaseManager()

def process_single_keyword_task(keyword, db_storage, max_visits, max_depth, max_seed_urls):
    clean_keyword = keyword.strip()
    if not clean_keyword: return
    try:
        log_status(f"[Start] Launching dedicated pipeline for '{clean_keyword}'")
        local_scraper = ScrapingHandler()
        if hasattr(local_scraper, 'MAX_RESULTS'):
            local_scraper.MAX_RESULTS = max_seed_urls
        local_extractor = LeadExtractor()
        if hasattr(local_extractor, 'MAX_VISITS'):
            local_extractor.MAX_VISITS = max_visits
        if hasattr(local_extractor, 'MAX_DEPTH'):
            local_extractor.MAX_DEPTH = max_depth
        local_validator = LeadValidator()
        local_input = keywordmodule()
        local_tool = LeadGenerationTool(
            input_module=local_input, scraper=local_scraper, storage=db_storage,
            extractor=local_extractor, validator=local_validator
        )
        local_tool.process_keyword(keyword=clean_keyword, extractor_instance=local_extractor)
        log_status(f"[Finish] Pipeline completed for '{clean_keyword}'")
    except Exception as e:
        log_status(f"Thread Error on '{clean_keyword}': {e}")

def run_extraction_batch(keywords_list, db_storage, max_visits, max_depth, max_seed_urls, max_workers):
    log_status(f"--- STARTING PARALLEL BATCH EXTRACTION (Max {max_workers} Concurrent) ---")
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = []
        for keyword in keywords_list:
            futures.append(executor.submit(
                process_single_keyword_task, keyword, db_storage, max_visits, max_depth, max_seed_urls
            ))
        for future in as_completed(futures):
            try:
                future.result()
            except Exception as e:
                log_status(f"Batch Execution Error: {e}")
    st.session_state['execution_status'] = "Success"
    st.session_state['scraping_thread'] = None

db_storage = initialize_storage()

# --- AUTHENTICATION ROUTING ---
if not st.session_state['is_logged_in']:
    # --- LANDING PAGE (Not Logged In) ---
    st.title("Welcome to GAP")
    st.markdown("##### *Bridging the distance between you and your next big client.*")
    st.divider()

    col_login, col_gap, col_signup = st.columns([1, 0.1, 1])

    with col_login:
        st.subheader("🔑 Log In")
        with st.form("custom_login_form", clear_on_submit=True):
            login_user = st.text_input("Username or Email")
            login_pass = st.text_input("Password", type="password")
            submit_login = st.form_submit_button("Log In", use_container_width=True)

            if submit_login:
                with open(ROOT_DIR / 'credentials.yaml') as file:
                    fresh_config = yaml.load(file, Loader=SafeLoader)
                users = fresh_config.get("credentials", {}).get("usernames", {})
                matched_user = None
                matched_username = None

                for k, v in users.items():
                    if login_user == k or login_user.lower() == v.get("email", "").lower():
                        matched_user = v
                        matched_username = k
                        break

                if matched_user:
                    hashed_pw = matched_user.get("password", "")
                    is_valid = False
                    try:
                        is_valid = stauth.Hasher.check_pw(login_pass, hashed_pw)
                    except Exception:
                        import bcrypt
                        is_valid = bcrypt.checkpw(login_pass.encode('utf-8'), hashed_pw.encode('utf-8'))

                    if is_valid:
                        st.session_state['is_logged_in'] = True
                        st.session_state['logged_name'] = matched_user.get("name", matched_username)
                        st.session_state['logged_username'] = matched_username
                        st.rerun()
                    else:
                        st.error("Incorrect Password.")
                else:
                    st.error("User not found.")

    with col_gap:
        st.empty()

    with col_signup:
        st.subheader("✨ Create an Account")
        with st.form("custom_signup_form", clear_on_submit=True):
            new_username = st.text_input("Username*")
            new_name = st.text_input("Full Name*")
            new_email = st.text_input("Email")
            new_password = st.text_input("Password*", type="password")
            submit_signup = st.form_submit_button("Register", use_container_width=True)

            if submit_signup:
                if not new_username or not new_password or not new_name:
                    st.error("Please fill in all required fields (*).")
                elif 'usernames' in config['credentials'] and new_username in config['credentials']['usernames']:
                    st.error("Username already exists. Please choose another.")
                else:
                    try:
                        hashed_pass = None
                        try:
                            hashed_pass = stauth.Hasher([new_password]).generate()[0]
                        except Exception:
                            import bcrypt
                            hashed_pass = bcrypt.hashpw(new_password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')

                        if 'usernames' not in config['credentials']:
                            config['credentials']['usernames'] = {}

                        config['credentials']['usernames'][new_username] = {
                            'email': new_email, 'name': new_name, 'password': hashed_pass, 'logged_in': False
                        }

                        with open(ROOT_DIR / 'credentials.yaml', 'w') as file:
                            yaml.dump(config, file, default_flow_style=False)
                        st.success("Account created successfully! You can now log in on the left.")
                    except Exception as e:
                        st.error(f"Error creating account: {e}")

else:
    # --- MAIN APP (Logged In) ---
    name = st.session_state.get('logged_name', 'User')

    st.sidebar.title("🧭 Menu")
    page = st.sidebar.selectbox("Navigate to:", ["Dashboard", "Settings", "About Us"])

    st.sidebar.divider()
    st.sidebar.write(f"Logged in as: **{name}**")

    if st.sidebar.button("Logout"):
        st.session_state['is_logged_in'] = False
        st.rerun()

    _thread = st.session_state.get('scraping_thread')
    is_running = bool(_thread and _thread.is_alive())

    # ==========================================
    # PAGE: DASHBOARD
    # ==========================================
    if page == "Dashboard":
        st.title("Lead Generation Dashboard")
        st.info(f"Status: {st.session_state['execution_status']}")

        tab_input, tab_results = st.tabs(["Input Keywords", "View Results"])

        with tab_input:
            st.write("Enter multiple keywords. The system will process them in parallel based on your settings.")
            keywords_input = st.text_area("Keywords (comma-separated):", placeholder="SEO London, Web Design NY, Coffee Paris...")

            if st.button("Start Extraction", type="primary", disabled=is_running):
                if keywords_input:
                    k_list = [k.strip() for k in keywords_input.split(",") if k.strip()]
                    st.session_state.update({'results': None, 'process_log': [], 'execution_status': "Processing..."})

                    st.session_state['scraping_thread'] = threading.Thread(
                        target=run_extraction_batch,
                        args=(
                            k_list, db_storage, st.session_state['max_visits'],
                            st.session_state['max_depth'], st.session_state['max_seed_urls'],
                            st.session_state['max_concurrent_workers']
                        )
                    )
                    st.session_state['scraping_thread'].start()
                    st.rerun()

        with tab_results:
            col1, col2 = st.columns([1, 1])
            with col1:
                st.subheader("Live Logs")
                if st.button("Refresh Logs"):
                    update_frontend_log()
                    st.rerun()
            with col2:
                if st.button("Clear Database"):
                    db_storage.clear_storage()
                    log_status("Storage cleared.")
                    st.rerun()

            update_frontend_log()
            st.code("\n".join(st.session_state['process_log']) if st.session_state['process_log'] else "Waiting for logs...")

            if is_running:
                time.sleep(2)
                st.rerun()

            st.divider()
            st.subheader("Database Search")

            all_keywords = db_storage.get_all_keywords()
            with st.expander("Search Filters", expanded=True):
                c1, c2 = st.columns([2, 1])
                with c1:
                    search_term = st.text_input("Search Company or Email")
                    selected_kws = st.multiselect("Filter by Source Keyword", all_keywords)
                with c2:
                    valid_only = st.checkbox("Valid Emails Only", value=True)

            results = db_storage.query_leads(search_term=search_term, selected_keywords=selected_kws, valid_only=valid_only)
            if results:
                df = pd.DataFrame([l.to_dict() for l in results])
                st.dataframe(df, use_container_width=True)
                csv_data = df.to_csv(index=False).encode('utf-8')
                st.download_button("Download CSV", csv_data, f'leads_{int(time.time())}.csv', 'text/csv')
            else:
                st.info("No leads found matching the criteria.")

    # ==========================================
    # PAGE: SETTINGS
    # ==========================================
    elif page == "Settings":
        st.title("System Settings")
        st.write("Configure the scraping parameters. Changes are applied to the next run.")

        if is_running:
            st.warning("A scraping task is currently running. Please wait for it to finish before changing settings.")

        st.subheader("Crawler Configuration")
        st.session_state['max_visits'] = st.number_input("Max Links Per Site", min_value=1, max_value=50, value=st.session_state['max_visits'], disabled=is_running)
        st.session_state['max_depth'] = st.slider("Max Scraping Depth", min_value=1, max_value=5, value=st.session_state['max_depth'], disabled=is_running)
        st.session_state['max_seed_urls'] = st.slider("Max Seed URLs per Keyword", min_value=1, max_value=50, value=st.session_state['max_seed_urls'], disabled=is_running)

        st.subheader("Performance Configuration")
        st.session_state['max_concurrent_workers'] = st.slider("Keywords to process simultaneously (Multi-threading)", min_value=1, max_value=10, value=st.session_state['max_concurrent_workers'], disabled=is_running, help="Higher numbers process more keywords at once but require more system memory and CPU.")

        st.success("Settings are saved automatically.")

    # ==========================================
    # PAGE: ABOUT US
    # ==========================================
    elif page == "About Us":
        st.title("About GAP")
        st.subheader("Bridging the distance between you and your next big client.")

        st.write("""
        Welcome to **GAP**, your ultimate AI-driven Lead Generation Tool.

        Finding high-quality B2B leads shouldn't feel like a guessing game. GAP was built to automate the heavy lifting of prospecting—utilizing intelligent web crawling algorithms and multi-threaded performance to aggregate, validate, and organize contact data at lightning speed.

        **Why GAP?**
        * **Multi-Threaded Engine:** Process multiple keywords and target markets simultaneously.
        * **Intelligent Crawling:** Deep-dive extraction that navigates websites to find hidden decision-makers.
        * **Built-In Validation:** Ensures the emails you get are real and ready for outreach.
        * **Centralized Database:** Search, filter, and export your curated leads directly to CSV.

        Close the gap. Reach your customers. Grow your revenue.
        """)

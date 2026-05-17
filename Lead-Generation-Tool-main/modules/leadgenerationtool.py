from typing import TypeVar
import os
import threading
import time
try:
    from .scrapinghandler import ScrapingHandler
    from .leadExtractor import LeadExtractor
    from .database_manager import DatabaseManager
    from .keywordmodule import keywordmodule
    from .LeadValidator import LeadValidator
    from .shared_log import log_status, LOG_QUEUE
    from .Lead import Lead
except (ImportError, ValueError):
    import sys
    project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if project_root not in sys.path:
        sys.path.insert(0, project_root)
    from modules.scrapinghandler import ScrapingHandler
    from modules.leadExtractor import LeadExtractor
    from modules.database_manager import DatabaseManager
    from modules.keywordmodule import keywordmodule
    from modules.LeadValidator import LeadValidator
    from modules.shared_log import log_status, LOG_QUEUE
    from modules.Lead import Lead

# Define the type alias for clarity
StorageType = TypeVar('StorageType', bound=DatabaseManager)

class LeadGenerationTool:
    def __init__(self, input_module: keywordmodule, scraper: ScrapingHandler, storage: StorageType, extractor: LeadExtractor = None, validator: LeadValidator = None):
        """
        Initializes the tool with dependencies.
        """
        self.input_module = input_module
        self.scraper = scraper
        self.storage = storage
        self.extractor = extractor
        self.validator = validator
        log_status("🔧 LeadGenerationTool initialized.")

    def process_keyword(self, keyword: str, extractor_instance: LeadExtractor = None, max_seed_urls: int = 3, MAX_DEPTH: int = 2, MAX_VISITS=3) -> list[Lead]:
        """
        Processes a single keyword: scrapes, extracts leads, and stores them WITH the keyword association.
        """
        for attempt in range(MAX_DEPTH + 1):
            try:
                # 1. Scrape the content
                log_status(f"🔍 Starting search and scraping for seed URLs for '{keyword}'... (attempt {attempt + 1}/{MAX_DEPTH + 1})")
                clean_urls = self.scraper.scrape_keyword(keyword)

                if not clean_urls:
                    log_status(f"🛑 Skipping keyword '{keyword}' due to failed scrape (no seed URLs found).")
                    return []

                # 2. Choose extractor
                extractor_to_use = extractor_instance or self.extractor
                if extractor_to_use is None:
                    log_status(f"🛑 No extractor available to process keyword '{keyword}'.")
                    return []

                # 3. Extract results
                log_status(f"🧩 Starting intelligent crawling and extraction from {len(clean_urls)} seed URLs...")

                # CHANGE: Pass the validator here so threads can use it
                extracted_leads = extractor_to_use.intelligent_scraper(clean_urls, validator=self.validator)

                valid_leads = [lead for lead in extracted_leads if lead is not None]

                # (Old validation loop removed because it is now done inside intelligent_scraper)

                # 4. Store the extracted leads LINKED to the keyword
                if valid_leads:
                    # Explicitly passing 'keyword' so the relational DB can link them!
                    count = self.storage.add_all_leads(valid_leads, keyword=keyword)
                    log_status(f"✅ Successfully extracted and stored {count} NEW leads for '{keyword}'.")
                else:
                    log_status(f"⚠️ No leads extracted for '{keyword}'.")

                return valid_leads

            except Exception as e:
                if attempt < MAX_DEPTH:
                    log_status(f"⚠️ Timeout/Error on attempt {attempt + 1}: {str(e)[:100]}... Retrying...")
                else:
                    log_status(f"⚠️ Skipping keyword '{keyword}' after {MAX_DEPTH + 1} attempts. Last error: {str(e)[:100]}")
                    return []

        return []

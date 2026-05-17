import os
from typing import List, Optional
from sqlalchemy import create_engine, Column, String, Integer, Table, ForeignKey, Boolean
from sqlalchemy.orm import sessionmaker, declarative_base, relationship
from .Lead import Lead  # Import the Lead data model
import queue
import threading

# Define the base class for declarative class definitions
Base = declarative_base()

# Initialize the log queue globally
LOG_QUEUE = queue.Queue()

# --- THREAD LOCK FOR SQLITE ---
# SQLite handles concurrent reads fine, but concurrent writes cause "Database is locked" errors.
# This lock ensures only one thread writes to the DB at a time.
DB_WRITE_LOCK = threading.Lock()

def log_status(message: str):
    """Safely puts a status message into the queue for Streamlit to read."""
    LOG_QUEUE.put(message)

# --- ASSOCIATION TABLE (Many-to-Many) ---
lead_keywords = Table(
    'lead_keywords', Base.metadata,
    Column('lead_id', Integer, ForeignKey('leads.id'), primary_key=True),
    Column('keyword_id', Integer, ForeignKey('keywords.id'), primary_key=True)
)

# --- ORM Model Definitions ---
class KeywordORM(Base):
    __tablename__ = 'keywords'
    id = Column(Integer, primary_key=True)
    word = Column(String(255), unique=True, nullable=False)
    leads = relationship("LeadORM", secondary=lead_keywords, back_populates="keywords")

class LeadORM(Base):
    __tablename__ = 'leads'
    id = Column(Integer, primary_key=True)
    name = Column(String(255), nullable=False)
    email = Column(String(255), nullable=True)
    website_url = Column(String(512), unique=True, nullable=False)
    scraped_at = Column(String(50), nullable=True)
    instagram_id = Column(String(255), nullable=True)
    is_email_valid = Column(Boolean, default=False)
    is_insta_valid = Column(Boolean, default=False)
    is_lead_valid = Column(Boolean, default=False)
    keywords = relationship("KeywordORM", secondary=lead_keywords, back_populates="leads", lazy='selectin')

    def to_dict(self):
        kw_string = ", ".join([k.word for k in self.keywords])
        return {
            'name': self.name,
            'email': self.email,
            'website_url': self.website_url,
            'scraped_at': self.scraped_at,
            'instagram_id': self.instagram_id,
            'is_email_valid': self.is_email_valid,
            'is_insta_valid': self.is_insta_valid,
            'is_lead_valid': self.is_lead_valid,
            'keywords': kw_string
        }

# --- Database Manager Class ---
class DatabaseManager:
    DB_FILE_NAME = 'leads_database_v2.db'

    def __init__(self, db_file: str = None):
        if db_file is None:
            current_dir = os.path.dirname(os.path.abspath(__file__))
            db_file = os.path.join(current_dir, self.DB_FILE_NAME)

        log_status(f"💾 Initializing Relational Database at: {db_file}")

        self.engine = create_engine(f'sqlite:///{db_file}')
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine)

    def add_all_leads(self, leads: List[Lead], keyword: str = None) -> int:
        """
        Thread-safe method to add leads and link them to a keyword.
        """
        # ACQUIRE LOCK (Wait if another thread is writing)
        with DB_WRITE_LOCK:
            session = self.Session()
            new_leads_added = 0
            try:
                kw_orm = None
                if keyword:
                    clean_kw = keyword.strip().lower()
                    kw_orm = session.query(KeywordORM).filter_by(word=clean_kw).first()
                    if not kw_orm:
                        kw_orm = KeywordORM(word=clean_kw)
                        session.add(kw_orm)
                        session.commit()

                for lead in leads:
                    existing_lead = session.query(LeadORM).filter_by(website_url=lead.source_url).first()

                    if existing_lead:
                        if kw_orm:
                            current_kws = [k.word for k in existing_lead.keywords]
                            if kw_orm.word not in current_kws:
                                existing_lead.keywords.append(kw_orm)
                                log_status(f"🔗 Linked existing lead '{existing_lead.name}' to keyword '{kw_orm.word}'")
                    else:
                        orm_lead = LeadORM(
                            name=lead.title,
                            email=getattr(lead, 'email', None),
                            website_url=lead.source_url,
                            scraped_at=lead.scraped_at,
                            instagram_id=getattr(lead, 'instagram_id', None),
                            is_email_valid=getattr(lead, 'is_email_valid', False),
                            is_insta_valid=getattr(lead, 'is_insta_valid', False),
                            is_lead_valid=getattr(lead, 'is_lead_valid', False)
                        )
                        if kw_orm:
                            orm_lead.keywords.append(kw_orm)
                        session.add(orm_lead)
                        new_leads_added += 1

                session.commit()
                return new_leads_added

            except Exception as e:
                session.rollback()
                print(f"❌ Database Error: {e}")
                return 0
            finally:
                session.close()

    def query_leads(self, search_term: str = None, selected_keywords: List[str] = None, valid_only: bool = False) -> List[LeadORM]:
        session = self.Session()
        try:
            query = session.query(LeadORM)
            if selected_keywords:
                query = query.join(LeadORM.keywords).filter(KeywordORM.word.in_(selected_keywords))
            if search_term:
                term = f"%{search_term}%"
                query = query.filter(
                    (LeadORM.name.like(term)) |
                    (LeadORM.email.like(term)) |
                    (LeadORM.website_url.like(term))
                )
            if valid_only:
                query = query.filter(LeadORM.email != 'No Email Found')
            return query.distinct().all()
        except Exception as e:
            print(f"❌ Search Error: {e}")
            return []
        finally:
            session.close()

    def get_all_keywords(self) -> List[str]:
        session = self.Session()
        try:
            keywords = session.query(KeywordORM).all()
            return [k.word for k in keywords]
        except Exception as e:
            return []
        finally:
            session.close()

    def clear_storage(self) -> None:
        with DB_WRITE_LOCK:
            session = self.Session()
            try:
                session.query(LeadORM).delete()
                session.query(KeywordORM).delete()
                session.query(lead_keywords).delete()
                session.commit()
            except Exception:
                session.rollback()
            finally:
                session.close()

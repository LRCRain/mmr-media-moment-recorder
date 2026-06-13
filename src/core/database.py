import os
import datetime
import shutil
from pathlib import Path
from contextlib import nullcontext
from peewee import (
    Proxy, Model, AutoField, CharField, DateTimeField, IntegerField, 
    BooleanField, FloatField, ForeignKeyField, TextField, SqliteDatabase
)
from src.core.data_models import ReviewEvent, EventType

# Define database proxy for dynamic switching
db_proxy = Proxy()
# Alias for backward compatibility
db = db_proxy

# Define default database file path (for backward compatibility or global settings)
DEFAULT_DB_PATH = os.path.join(os.getcwd(), "review_machine.db")

class BaseModel(Model):
    class Meta:
        database = db_proxy

class Project(BaseModel):
    """
    Represents a tracking project (e.g., "Playing Elden Ring", "Reading Three Body Problem")
    """
    id = AutoField()
    name = CharField()
    media_type = CharField() # Store MediaType enum value
    target_path = CharField(null=True) # Exe path or file path
    target_name = CharField(null=True) # Window title or identifier
    
    # Custom cover image path
    cover_path = CharField(null=True) 
    
    created_at = DateTimeField(default=datetime.datetime.now)
    last_active = DateTimeField(default=datetime.datetime.now)
    
    # Configuration snapshots
    config_interval = IntegerField(default=60)
    config_enable_ocr = BooleanField(default=True)
    config_enable_snapshot = BooleanField(default=True)
    config_screenshot_format = CharField(default="png")
    config_screenshot_quality = IntegerField(default=100)
    session_gap_threshold = IntegerField(default=1800) # Seconds (30 mins)

    # Statistics
    total_duration = FloatField(default=0.0) # Seconds
    total_highlights = IntegerField(default=0)
    total_lowlights = IntegerField(default=0)
    total_bored = IntegerField(default=0)

    @property
    def content_duration(self):
        """Total duration of all episodes (video length)"""
        try:
            return sum(ep.duration_seconds for ep in self.episodes)
        except Exception:
            return 0.0

    def get_latest_screenshot(self):
        """Get the path of the latest screenshot for this project"""
        try:
            event = (EventLog
                    .select()
                    .where(
                        (EventLog.project == self) & 
                        (EventLog.screenshot_path.is_null(False))
                    )
                    .order_by(EventLog.timestamp.desc())
                    .first())
            if event:
                return event.screenshot_path
        except Exception:
            pass
        return None

class Episode(BaseModel):
    """
    Represents a specific episode/video file within a Project.
    """
    id = AutoField()
    project = ForeignKeyField(Project, backref='episodes', on_delete='CASCADE')
    file_path = CharField() # Absolute path to video file
    filename = CharField() # Original filename
    title = CharField() # Display title (e.g. "第1集：XXX")
    order = IntegerField(default=0) # Sorting order
    duration_seconds = FloatField(default=0.0, null=True) # Length of the video file
    
class EventLog(BaseModel):
    """
    Represents a single event (Snapshot, Highlight, etc.)
    Mapped from ReviewEvent
    """
    id = CharField(primary_key=True) # UUID from ReviewEvent
    project = ForeignKeyField(Project, backref='events')
    episode = ForeignKeyField(Episode, backref='events', null=True) # Optional link to Episode
    timestamp = DateTimeField()
    event_type = CharField() # Store EventType enum value
    
    # Content
    screenshot_path = CharField(null=True)
    ocr_text = TextField(null=True)
    
    # Metadata
    source_title = CharField(null=True)
    sub_context = CharField(null=True) # Episode Name, Chapter, etc.
    url = CharField(null=True) # Browser URL or Resource URI
    process_name = CharField(null=True)
    
    # Progress
    progress_current = FloatField(null=True)
    progress_total = FloatField(null=True)
    
    # User Input
    user_comment = TextField(null=True)

def delete_project_completely(project_id: int, delete_snapshots: bool = True) -> dict:
    project = Project.get_by_id(project_id)

    screenshot_paths = []
    if delete_snapshots:
        screenshot_paths = [
            row.screenshot_path
            for row in (
                EventLog.select(EventLog.screenshot_path)
                .where((EventLog.project == project_id) & (EventLog.screenshot_path.is_null(False)))
            )
        ]

    with db_proxy.atomic():
        deleted_events = EventLog.delete().where(EventLog.project == project_id).execute()
        _ = Episode.delete().where(Episode.project == project_id).execute()
        deleted_projects = Project.delete().where(Project.id == project_id).execute()

    deleted_files = 0
    deleted_project_folder = False

    if delete_snapshots:
        snapshots_root = Path(os.getcwd()) / "snapshots"
        snapshots_root_resolved = snapshots_root.resolve()

        for screenshot_path in screenshot_paths:
            if not screenshot_path:
                continue
            try:
                resolved_path = Path(screenshot_path).resolve()
                if resolved_path == snapshots_root_resolved or snapshots_root_resolved in resolved_path.parents:
                    resolved_path.unlink(missing_ok=True)
                    deleted_files += 1
            except Exception:
                pass

        try:
            project_folder = snapshots_root / project.name
            if project_folder.exists():
                shutil.rmtree(project_folder, ignore_errors=True)
                deleted_project_folder = True
        except Exception:
            pass

    return {
        "deleted_projects": deleted_projects,
        "deleted_events": deleted_events,
        "deleted_snapshot_files": deleted_files,
        "deleted_snapshot_project_folder": deleted_project_folder,
    }

def ensure_db_schema(db_instance):
    """
    Ensures tables exist and migrations are applied on the given database instance.
    """
    # We must bind models to the instance to create tables correctly if they are not already bound
    # However, create_tables can accept a list of models.
    # If the models are bound to a Proxy, and we want to create tables on a different DB,
    # we should use bind_ctx.
    
    with db_instance.bind_ctx([Project, Episode, EventLog]):
        db_instance.create_tables([Project, Episode, EventLog], safe=True)
        
        # Simple Migration: Check for new columns and add them if missing
        try:
            from playhouse.migrate import SqliteMigrator, migrate
            migrator = SqliteMigrator(db_instance)

            # Check if 'total_duration' exists in 'project' table
            columns = [c.name for c in db_instance.get_columns('project')]
            if 'total_duration' not in columns:
                print(f"Migrating Project table on {db_instance}: adding stats columns...")
                migrate(
                    migrator.add_column('project', 'total_duration', FloatField(default=0.0)),
                    migrator.add_column('project', 'total_highlights', IntegerField(default=0)),
                    migrator.add_column('project', 'total_lowlights', IntegerField(default=0)),
                    migrator.add_column('project', 'total_bored', IntegerField(default=0)),
                )

            # Check for cover_path
            if 'cover_path' not in columns:
                print(f"Migrating Project table on {db_instance}: adding cover_path...")
                migrate(
                    migrator.add_column('project', 'cover_path', CharField(null=True)),
                )
            
            # Check eventlog columns
            event_columns = [c.name for c in db_instance.get_columns('eventlog')]
            
            # 1. sub_context
            if 'sub_context' not in event_columns:
                print(f"Migrating EventLog table on {db_instance}: adding sub_context...")
                migrate(
                    migrator.add_column('eventlog', 'sub_context', CharField(null=True)),
                )
                
            # 2. episode_id
            if 'episode_id' not in event_columns:
                print(f"Migrating EventLog table on {db_instance}: adding episode_id...")
                # Use IntegerField for SQLite migration stability, acts as FK
                migrate(
                    migrator.add_column('eventlog', 'episode_id', IntegerField(null=True)),
                )

            # 3. url
            if 'url' not in event_columns:
                print(f"Migrating EventLog table on {db_instance}: adding url...")
                migrate(
                    migrator.add_column('eventlog', 'url', CharField(null=True)),
                )

            # 4. Episode duration
            episode_columns = [c.name for c in db_instance.get_columns('episode')]
            if 'duration_seconds' not in episode_columns:
                print(f"Migrating Episode table on {db_instance}: adding duration_seconds...")
                migrate(
                    migrator.add_column('episode', 'duration_seconds', FloatField(default=0.0)),
                )

            # 5. Project Session Gap
            if 'session_gap_threshold' not in columns:
                print(f"Migrating Project table on {db_instance}: adding session_gap_threshold...")
                migrate(
                    migrator.add_column('project', 'session_gap_threshold', IntegerField(default=1800)),
                )

            # 6. Screenshot Config
            if 'config_screenshot_format' not in columns:
                print(f"Migrating Project table on {db_instance}: adding screenshot config...")
                migrate(
                    migrator.add_column('project', 'config_screenshot_format', CharField(default="png")),
                    migrator.add_column('project', 'config_screenshot_quality', IntegerField(default=100)),
                )
                
        except Exception as e:
            print(f"Migration warning for {db_instance}: {e}")

def init_db(db_path: str = None):
    """
    Initialize the database connection and tables.
    If db_path is provided, connects to that specific file.
    Otherwise, uses the default DEFAULT_DB_PATH.
    """
    target_path = db_path if db_path else DEFAULT_DB_PATH
    
    # Ensure directory exists
    os.makedirs(os.path.dirname(target_path), exist_ok=True)
    
    # Create actual database instance
    real_db = SqliteDatabase(target_path, pragmas={'journal_mode': 'wal'})
    
    # Initialize the proxy
    db_proxy.initialize(real_db)
    
    db_proxy.connect()
    
    # Ensure Schema
    ensure_db_schema(db_proxy)
    
    # Don't close immediately, keep it open for the session
    # db_proxy.close() 

def update_project_stats(project_id: int, duration_delta: float = 0, 
                         highlight: int = 0, lowlight: int = 0, bored: int = 0, database=None):
    """Update project statistics"""
    if duration_delta == 0 and highlight == 0 and lowlight == 0 and bored == 0:
        return

    # Use specified DB or global proxy
    # Note: bind_ctx is sufficient for model binding, but for transaction we might need atomic()
    # If database is provided, we should use its context.
    
    # For simplicity, if database is provided, assume it's already connected.
    # If using bind_ctx, we don't need atomic explicitly unless we want transaction.
    # Peewee operations are auto-commit by default unless in transaction.
    
    if database:
        with database.bind_ctx([Project]):
            _do_update_stats(project_id, duration_delta, highlight, lowlight, bored)
    else:
        _do_update_stats(project_id, duration_delta, highlight, lowlight, bored)

def _do_update_stats(project_id, duration_delta, highlight, lowlight, bored):
    query = Project.update(
        total_duration=Project.total_duration + duration_delta,
        total_highlights=Project.total_highlights + highlight,
        total_lowlights=Project.total_lowlights + lowlight,
        total_bored=Project.total_bored + bored,
        last_active=datetime.datetime.now()
    ).where(Project.id == project_id)
    query.execute()

def save_event(project_id: int, event: ReviewEvent, database=None):
    """
    Helper to save a Pydantic ReviewEvent to the database.
    Also updates project stats.
    """
    db_to_use = database or db_proxy
    
    if database:
        # If specific DB, we need to bind all models
        context_mgr = database.bind_ctx([Project, Episode, EventLog])
    else:
        context_mgr = db_proxy.atomic()

    with context_mgr:
        # Auto-Link to Episode if sub_context matches
        # Auto-Link to Episode if sub_context matches

        episode_id = None
        if event.sub_context:
            # Try to match by filename
            # sub_context from VideoHandler is the window title, which usually contains the filename
            try:
                # Find all episodes for this project
                episodes = list(Episode.select().where(Episode.project == project_id))
                
                # Heuristic: If Episode filename is in window title (sub_context)
                for ep in episodes:
                    if ep.filename and ep.filename in event.sub_context:
                        episode_id = ep.id
                        break
                        
                # If not found, try fuzzy match or title match?
                if not episode_id:
                    for ep in episodes:
                        if ep.title and ep.title in event.sub_context:
                            episode_id = ep.id
                            break
            except Exception as e:
                print(f"Error matching episode: {e}")

        # Update project last active time and stats
        # Determine stats increments
        h, l, b = 0, 0, 0
        if event.event_type == EventType.HIGHLIGHT: h = 1
        elif event.event_type == EventType.LOWLIGHT: l = 1
        elif event.event_type == EventType.BORED: b = 1
        
        # We don't update duration here, that's handled separately or via specific progress events
        update_project_stats(project_id, highlight=h, lowlight=l, bored=b)
        
        # Auto-update Episode duration if available
        if episode_id and event.progress_total and event.progress_total > 0:
            try:
                Episode.update(duration_seconds=event.progress_total)\
                       .where((Episode.id == episode_id) & (Episode.duration_seconds < event.progress_total))\
                       .execute()
            except Exception as e:
                print(f"Error updating episode duration: {e}")

        # Create event log
        return EventLog.create(
            id=event.event_id,
            project=project_id,
            episode=episode_id, # Link Episode
            timestamp=event.timestamp,
            event_type=event.event_type,
            screenshot_path=event.screenshot_path,
            ocr_text=event.ocr_text,
            source_title=event.source_title,
            sub_context=event.sub_context,
            url=event.url,
            process_name=event.process_name,
            progress_current=event.progress_current,
            progress_total=event.progress_total,
            user_comment=event.user_comment
        )

def delete_event(event_id: str, database=None) -> bool:
    """
    Delete a single event by ID, including its screenshot file.
    Returns True if successful.
    """
    try:
        db_to_use = database or db_proxy
        if database:
            context_mgr = database.bind_ctx([EventLog])
        else:
            context_mgr = db_proxy.atomic() # Dummy context if no bind needed

        with context_mgr:
            event = EventLog.get_or_none(EventLog.id == event_id)
            if not event:
                return False
                
            # Delete Screenshot
            if event.screenshot_path:
                try:
                    path = Path(event.screenshot_path).resolve()
                    if path.exists():
                        path.unlink()
                except Exception:
                    pass # Ignore file errors
                    
            # Delete DB Record
            event.delete_instance()
            return True
    except Exception as e:
        print(f"Error deleting event {event_id}: {e}")
        return False

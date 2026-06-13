import os
import shutil
import json
from pathlib import Path
from src.core.database import init_db, Project, Episode, db_proxy

class ProjectPackageManager:
    """
    Manages the "Project Bundle" structure (Folder-based project).
    Structure:
    ProjectName/
      ├── project.db
      └── snapshots/
    """
    
    @staticmethod
    def create_new_project(parent_dir: str, project_name: str, initial_data: dict) -> str:
        """
        Creates a new project folder and initializes the database.
        Returns the full path to the project folder.
        """
        # 1. Create Folder
        # Sanitize name
        safe_name = "".join([c for c in project_name if c.isalnum() or c in (' ', '-', '_')]).strip()
        project_dir = os.path.join(parent_dir, safe_name)
        
        if os.path.exists(project_dir):
            # If folder exists, check if it's a valid project or just debris
            if os.path.exists(os.path.join(project_dir, "project.db")):
                raise FileExistsError(f"Project folder already exists: {project_dir}")
            else:
                # Not a valid project (no db), likely debris from failed delete.
                # Try to clean it up so we can recreate it.
                try:
                    shutil.rmtree(project_dir)
                except Exception as e:
                    raise FileExistsError(f"Target folder exists and cannot be cleaned: {project_dir}. Please delete it manually.")
            
        os.makedirs(project_dir)
        
        # 2. Create snapshots folder
        snapshots_dir = os.path.join(project_dir, "snapshots")
        os.makedirs(snapshots_dir)
        
        # 3. Init DB
        db_path = os.path.join(project_dir, "project.db")
        # Initialize DB at this path
        # Note: This will switch the GLOBAL db connection to this new project
        init_db(db_path)
        
        # 4. Create Project Record
        with db_proxy.atomic():
            p = Project.create(
                name=project_name,
                media_type=initial_data.get('media_type', 'game'),
                target_path=initial_data.get('target_path'),
                target_name=initial_data.get('target_name'),
                config_enable_ocr=initial_data.get('enable_ocr', True),
                config_enable_snapshot=initial_data.get('enable_snapshot', True)
            )
            
            # Create Episodes if any
            if initial_data.get('episodes'):
                for ep in initial_data['episodes']:
                    Episode.create(
                        project=p,
                        file_path=ep['path'],
                        filename=ep['filename'],
                        title=ep['title'],
                        order=ep['order']
                    )
                    
        return project_dir

    @staticmethod
    def open_project(project_dir: str):
        """
        Opens an existing project folder.
        """
        if not os.path.exists(project_dir):
            raise FileNotFoundError(f"Project folder not found: {project_dir}")
            
        db_path = os.path.join(project_dir, "project.db")
        if not os.path.exists(db_path):
            raise FileNotFoundError(f"Invalid project: project.db not found in {project_dir}")
            
        # Switch DB connection
        init_db(db_path)
        
        # Return the Project object (assuming single project per DB)
        return Project.select().first()

    @staticmethod
    def get_project_info(project_dir: str):
        """
        Reads project info without fully switching the global DB session?
        Ideally we want to just read the name/stats for the "Recent Projects" list.
        But Peewee is tied to the global proxy. 
        For now, we might rely on a separate metadata file (project.json) if we wanted to be fast,
        but for simplicity, we just assume the MRU list has cached metadata, 
        or we accept that we don't scan folders deep.
        """
        pass

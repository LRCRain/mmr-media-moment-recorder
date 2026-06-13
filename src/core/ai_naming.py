import json
import requests
from PySide6.QtCore import QSettings

class AINamingService:
    def __init__(self):
        self.settings = QSettings("Trae", "ReviewMachine")
        
    def get_api_key(self):
        return self.settings.value("ai/deepseek_key", "")
        
    def get_base_url(self):
        return self.settings.value("ai/deepseek_base", "https://api.deepseek.com")
        
    def get_model(self):
        return self.settings.value("ai/deepseek_model", "deepseek-chat")
        
    def parse_filenames(self, filenames: list[str]) -> list[dict]:
        """
        Uses DeepSeek API to parse filenames into structured episode data.
        Returns list of dicts: {'filename': str, 'title': str, 'order': int}
        """
        api_key = self.get_api_key()
        if not api_key:
            raise ValueError("API Key not configured. Please set it in Global Settings.")
            
        base_url = self.get_base_url()
        model_name = self.get_model()
        
        prompt = f"""
You are a file renaming assistant. I will provide a list of video filenames.
Please extract the episode number and a clean display title for each file.
If the filename contains a specific title (e.g. "Naruto - 01 - Enter Naruto.mp4"), use that.
If it only has a number, generate a title like "Episode 01".
Return ONLY a valid JSON array of objects with keys: "filename", "title", "episode_number" (integer).
Do not include markdown formatting or explanations.

Filenames:
{json.dumps(filenames, ensure_ascii=False)}
"""
        
        try:
            response = requests.post(
                f"{base_url}/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json"
                },
                json={
                    "model": model_name,
                    "messages": [
                        {"role": "system", "content": "You are a helpful assistant that parses filenames into structured episode data. Return pure JSON."},
                        {"role": "user", "content": prompt}
                    ],
                    "temperature": 0.1
                },
                timeout=15
            )
            
            response.raise_for_status()
            data = response.json()
            content = data['choices'][0]['message']['content'].strip()
            
            # Clean potential markdown code blocks
            if content.startswith("```json"):
                content = content[7:]
            if content.endswith("```"):
                content = content[:-3]
                
            parsed_list = json.loads(content)
            
            # Normalize and sort
            results = []
            for item in parsed_list:
                results.append({
                    "filename": item.get("filename"),
                    "title": item.get("title", item.get("filename")),
                    "order": item.get("episode_number", 0)
                })
                
            # Sort by order
            results.sort(key=lambda x: x['order'])
            return results
            
        except Exception as e:
            print(f"AI Naming Error: {e}")
            # Fallback: Use filenames as titles
            fallback = []
            for i, fname in enumerate(filenames):
                fallback.append({
                    "filename": fname,
                    "title": fname,
                    "order": i + 1
                })
            return fallback

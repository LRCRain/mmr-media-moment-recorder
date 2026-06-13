import win32gui
import win32con
import win32api

def get_window_rect(hwnd):
    try:
        return win32gui.GetWindowRect(hwnd)
    except:
        return None

def get_client_rect_screen(hwnd):
    try:
        # GetClientRect returns (0, 0, width, height) relative to window
        client_rect = win32gui.GetClientRect(hwnd)
        # Convert top-left (0,0) to screen coordinates
        pt_top_left = win32gui.ClientToScreen(hwnd, (0, 0))
        # Convert bottom-right (width, height) to screen coordinates
        pt_bottom_right = win32gui.ClientToScreen(hwnd, (client_rect[2], client_rect[3]))
        
        return (pt_top_left[0], pt_top_left[1], pt_bottom_right[0], pt_bottom_right[1])
    except Exception as e:
        print(f"Error getting client rect: {e}")
        return None

def enum_child_windows(parent_hwnd):
    print(f"\n--- Enumerating Child Windows for HWND: {parent_hwnd} ---")
    def callback(hwnd, ctx):
        class_name = win32gui.GetClassName(hwnd)
        title = win32gui.GetWindowText(hwnd)
        rect = get_window_rect(hwnd)
        print(f"Child HWND: {hwnd}, Class: {class_name}, Title: '{title}', Rect: {rect}")
        
    win32gui.EnumChildWindows(parent_hwnd, callback, None)

def main():
    print("Searching for PotPlayer...")
    
    def callback(hwnd, ctx):
        if win32gui.IsWindowVisible(hwnd):
            title = win32gui.GetWindowText(hwnd)
            class_name = win32gui.GetClassName(hwnd)
            if "PotPlayer" in class_name or "PotPlayer" in title:
                print(f"\nFOUND POTPLAYER!")
                print(f"HWND: {hwnd}")
                print(f"Title: {title}")
                print(f"Class: {class_name}")
                
                # 1. Window Rect (Full window including borders)
                window_rect = get_window_rect(hwnd)
                print(f"Window Rect (x, y, x2, y2): {window_rect}")
                if window_rect:
                    w = window_rect[2] - window_rect[0]
                    h = window_rect[3] - window_rect[1]
                    print(f"Size: {w}x{h}")

                # 2. Client Rect (Content area only)
                client_rect = get_client_rect_screen(hwnd)
                print(f"Client Rect (Screen Coords): {client_rect}")
                if client_rect:
                    cw = client_rect[2] - client_rect[0]
                    ch = client_rect[3] - client_rect[1]
                    print(f"Client Size: {cw}x{ch}")
                    
                # 3. Check Child Windows
                enum_child_windows(hwnd)
                
    win32gui.EnumWindows(callback, None)

if __name__ == "__main__":
    main()

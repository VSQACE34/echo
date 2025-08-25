import os

def find_exe_files(root_dir):
    exe_files = []
    for root, dirs, files in os.walk(root_dir, topdown=True):
        for file in files:
            if file.lower().endswith('.exe'):
                exe_files.append(os.path.join(root, file))
    return exe_files

def main():
    # List all logical drives on Windows (e.g., C:, D:)
    drives = [chr(x) + ':\\' for x in range(65, 91) if os.path.exists(chr(x) + ':\\')]
    
    all_exe_files = []
    for drive in drives:
        print(f"Searching in {drive}...")
        try:
            all_exe_files.extend(find_exe_files(drive))
        except Exception as e:
            print(f"Error searching {drive}: {e}")
    
    # Write the list to a file
    with open('exe_files.txt', 'w', encoding='utf-8') as f:
        for path in all_exe_files:
            f.write(path + '\n')
    
    print(f"Found {len(all_exe_files)} .exe files. List saved to 'exe_files.txt'.")

if __name__ == "__main__":
    main()
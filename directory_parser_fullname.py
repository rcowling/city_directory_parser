import re
import pandas as pd
import os

# --- Core Parsing Logic ---

def clean_text_chunk(text_chunk):
    """
    1. Merges lines split by a hyphen-newline pattern (e.g., "Bel-\ntrami").
    2. Filters out non-entry lines (ads, headers, cross-references, business listings).
    """
    # 1. Merge hyphenated lines
    cleaned_text = re.sub(r'-\s*\n\s*', '', text_chunk, flags=re.MULTILINE)
    
    # 2. Split and filter lines
    lines = cleaned_text.strip().split('\n')
    filtered_lines = []
    
    # Keywords often found in ads, headers, or lines that are not typical directory entries
    non_entry_keywords = [
        'ONE-PRICE', 'FURNITURE', 'PHONE', 'DIRECTORY', 'PIANOS', 'REAL ESTATE', 
        'OPTOMETRISTS', 'STANDS FOR', 'CHURCH', 'PACKERS', 'HOTEL', 'DRUGGIST', 
        'Crockery', 'Flour and Feed', 'Mngr', 'Proprs', 'Pastor', 'see', 'Co\.',
        'AGENT FOR', 'DEALER', 'SALVATION ARMY', 'LUMBER CO', 'W. G. Schroeder', 
        'M. E. IBERTSON', 'GEO. A. HANSON', 'C. J. PRYOR', 'Optometrists'
    ]

    for line in lines:
        line = line.strip()
        if not line:
            continue
        
        # Filter cross-references (e.g., "Stewart, see Stuart")
        if re.search(r',\s*see\s', line, re.IGNORECASE):
            continue
        
        # Check if the line looks like an entry: Last, First/Title, Occupation...
        is_entry_format = re.match(r'^\s*[\w\s\'-]+?,\s*[\w\.\s]+?,\s*', line)

        # Filter lines containing ad/header keywords, UNLESS they follow a clear entry format.
        if any(re.search(word, line, re.IGNORECASE) for word in non_entry_keywords):
            if not is_entry_format:
                continue
        
        # Filter all-caps lines that aren't preceded by a Last Name, First Name pattern
        if line.isupper() and not is_entry_format:
            continue

        filtered_lines.append(line)
        
    return '\n'.join(filtered_lines)


def parse_directory_chunk(text_chunk):
    """
    Parses a chunk of directory text into structured data using a focused, 
    multi-stage approach for reliable field separation.
    """
    
    cleaned_text = clean_text_chunk(text_chunk)

    parsed_data = []

    for line in cleaned_text.strip().split('\n'):
        line = line.strip()
        if not line:
            continue

        # Stage 1: Split by the FIRST comma to get Last Name and the rest.
        parts = line.split(',', 1)
        if len(parts) != 2:
            continue # Not a standard entry

        last_name_raw = parts[0].strip()
        rest_of_line = parts[1].strip()

        # Stage 2: Use regex on the 'rest_of_line' to reliably split Initials, Occupation, and Address.
        # This approach anchors the split around the 'res/bds/rms' keywords.
        internal_pattern = re.compile(
            r'([\w\s\.\(\)\&]+?)\s*,'                                # Group 1: First Name/Initials/Title (Requires comma after this)
            r'(.*?)\s*'                                              # Group 2: Occupation (Non-greedy, captures everything until address keyword)
            r'(?:(res|bds|boards|rms)\s+)(.*)'                       # Group 3/4: Address keyword and info
            r'$', re.IGNORECASE
        )
        
        # Also handle entries where the occupation is empty (e.g., just "Miss Guida E, , 516...")
        no_occupation_pattern = re.compile(
            r'([\w\s\.\(\)\&]+?)\s*,'                                # Group 1: First Name/Initials/Title (Requires comma after this)
            r'\s*,'                                                  # Empty occupation field (must match two commas)
            r'(?:(res|bds|boards|rms)\s+)(.*)'                       # Group 2/3: Address keyword and info
            r'$', re.IGNORECASE
        )

        match = internal_pattern.match(rest_of_line)
        occupation_raw = ""
        address_raw = ""

        if not match:
             # Try matching the no-occupation pattern
             match_no_occ = no_occupation_pattern.match(rest_of_line)
             if match_no_occ:
                 first_name_title_raw, address_keyword, address_raw = match_no_occ.groups()
                 occupation_raw = ""
             else:
                 continue
        else:
             first_name_title_raw, occupation_raw, address_keyword, address_raw = match.groups()

        # --- NEW LOGIC: WIFE NAME EXTRACTION & ADDRESS CLEANUP ---
        wife_name = None
        # Pattern to find a name in parentheses at the very end of the address_raw
        # This will also work if there is a comma before the parenthesis (e.g., "st, (Name)")
        wife_match = re.search(r'\s*\(([^)]+)\)$', address_raw)
        
        if wife_match:
            # 1. Extract the name, capitalize it
            wife_name = wife_match.group(1).strip().title()
            
            # 2. Remove the wife's name and parentheses from the address_raw
            # Remove with a preceding comma
            address_raw = re.sub(r',\s*\(([^)]+)\)$', '', address_raw).strip() 
            # Remove without a preceding comma (in case the comma was already stripped/missed)
            address_raw = re.sub(r'\s*\(([^)]+)\)$', '', address_raw).strip()

        # --- Name Cleaning ---
        last_name = last_name_raw.title()
        
        first_name = first_name_title_raw.strip()
        # Clean up First Name: Remove titles, firm info, and "widow" notes
        first_name = re.sub(r'\(wid.*?\)', '', first_name, flags=re.IGNORECASE).strip()
        first_name = re.sub(r'\(.*?\)', '', first_name, flags=re.IGNORECASE).strip() 
        
        parts = first_name.split()
        # Filter out standard titles (Mr, Mrs, Miss, Dr, etc.)
        first_name_parts = [p for p in parts if not re.match(r'(mr|mrs|miss|dr|rev)\.?$', p, re.IGNORECASE)]
        first_name = ' '.join(first_name_parts).strip().title()
        
        # --- Occupation Cleaning ---
        occupation = occupation_raw.strip().strip(',').title() 
        
        # --- Address Cleaning ---
        street_address_parts = re.split(r'[\(,]', address_raw)
        street_address = street_address_parts[0].strip()
        
        parsed_data.append({
            'first_name': first_name if first_name else None,
            'last_name': last_name,
            'wife_name': wife_name,
            'occupation': occupation,
            'street_address': street_address
        })
        
    return parsed_data

# --- File Handling Functions ---

def read_text_file(filepath):
    """Reads the entire content of a text file."""
    try:
        # Tries common encodings for directory data
        for encoding in ['utf-8', 'latin-1', 'cp1252']:
            try:
                with open(filepath, 'r', encoding=encoding) as f:
                    return f.read()
            except UnicodeDecodeError:
                continue
        raise Exception("Could not decode file with standard encodings.")
    except FileNotFoundError:
        print(f"Error: The file '{filepath}' was not found.")
        return None
    except Exception as e:
        print(f"An error occurred while reading the file: {e}")
        return None

def write_data_to_csv(data_list, filename):
    """Writes the list of dictionaries to a CSV file."""
    if not data_list:
        print("No entries were parsed, CSV not created.")
        return
    
    df = pd.DataFrame(data_list)
    # Ensure correct column order and rename for final output
    df = df.rename(columns={'first_name': 'First Name', 'last_name': 'Last Name',
                            'wife_name': 'Wife Name',
                            'occupation': 'Occupation', 'street_address': 'Street Address'})
    df = df[['First Name', 'Last Name', 'Wife Name', 'Occupation', 'Street Address']]
    df.to_csv(filename, index=False, encoding='utf-8')
    print(f"\n✅ Success! Data saved to '{filename}' with {len(data_list)} entries.")
    
# --- Main Execution Block ---

def process_file(input_filename='input_directory.txt', output_filename='parsed_city_directory_data_FINAL.csv'):
    """Orchestrates the reading, parsing, and writing process."""
    print(f"Starting process: Reading from '{input_filename}'...")
    
    full_text = read_text_file(input_filename)
    
    if full_text is None:
        return

    print("Parsing text and extracting entries...")
    final_data = parse_directory_chunk(full_text)

    # Cleanup loop using the CORRECT lowercase key: 'first_name'
    for entry in final_data:
        if entry['first_name'] and len(entry['first_name']) <= 3 and entry['first_name'].isupper():
            # This block can be used for any final adjustments to initials if needed
            pass

    write_data_to_csv(final_data, output_filename)

if __name__ == '__main__':
    # Save your directory text into 'input_directory.txt' and run this script.
    process_file()

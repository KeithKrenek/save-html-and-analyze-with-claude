# Browser HTML Saver

A simple script that opens URLs in a real browser and saves the rendered HTML. Perfect for sites with bot detection (like Amazon) or heavy JavaScript.

## Setup

```bash
# Install Playwright
pip install playwright

# Install browser (one-time setup, downloads Chromium)
playwright install chromium
```

## Usage

```bash
# Create a text file with your URLs (one per line)
# Then run:
python save_html_from_urls.py urls.txt

# Custom output directory:
python save_html_from_urls.py urls.txt --output-dir ./my_pages

# Run headless (no visible browser, faster):
python save_html_from_urls.py urls.txt --headless

# Longer delay for slow-loading pages:
python save_html_from_urls.py urls.txt --delay 5
```

## What It Does

1. Opens a real Chromium browser
2. Navigates to each URL in sequence
3. Waits for the page to fully load (including JavaScript)
4. Saves the complete HTML to a file
5. Creates a manifest file mapping filenames to URLs

## Output

```
html_pages/
├── 001_amazon.com_B0C552YF97.html
├── 002_amazon.com_B0C6KB7WBS.html
├── 003_homedepot.com_339539087.html
└── _manifest.txt
```

The `_manifest.txt` file maps each saved file back to its original URL.

## Tips

- **Visible mode** (default): You can watch the browser and manually solve CAPTCHAs if needed
- **Headless mode** (`--headless`): Faster, but you can't intervene
- **Increase delay** (`--delay 5`): For pages that load content slowly

## Next Step: Extract Data

After saving HTML files, upload them to Claude with a prompt like:

> I have HTML files from product pages. For each file, please extract:
> - Title
> - Price and currency  
> - Description
> - Image URLs
> - Brand
> - Key features
> - Specifications
> 
> Output as a CSV with columns matching this schema: [paste your schema]

You can upload multiple HTML files at once (Claude supports batch file uploads).

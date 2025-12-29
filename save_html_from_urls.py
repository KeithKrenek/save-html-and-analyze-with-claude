#!/usr/bin/env python3
"""
Browser HTML Saver
==================
Opens each URL in a real browser, waits for it to load, and saves the HTML.
Uses Playwright for browser automation.

Usage:
    python save_html_from_urls.py urls.txt --output-dir ./html_pages

Requirements:
    pip install playwright
    playwright install chromium
"""

import argparse
import os
import re
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeout


def sanitize_filename(url: str, index: int) -> str:
    """Create a safe filename from a URL"""
    parsed = urlparse(url)
    
    # Extract meaningful parts
    domain = parsed.netloc.replace("www.", "")
    path = parsed.path.strip("/")
    
    # Try to get product ID or slug from path
    if path:
        # Get last meaningful segment
        segments = [s for s in path.split("/") if s and s not in ("dp", "p", "product", "listing")]
        slug = segments[-1] if segments else ""
    else:
        slug = ""
    
    # Clean up the slug
    slug = re.sub(r'[^\w\-]', '_', slug)[:50]
    
    # Create filename: index_domain_slug.html
    if slug:
        filename = f"{index:03d}_{domain}_{slug}.html"
    else:
        filename = f"{index:03d}_{domain}.html"
    
    return filename


def save_pages(urls: list[str], output_dir: Path, headless: bool = False, delay: float = 2.0):
    """
    Open each URL in a browser and save the HTML.
    
    Args:
        urls: List of URLs to process
        output_dir: Directory to save HTML files
        headless: Run browser without GUI (faster but less visible)
        delay: Seconds to wait after page load for dynamic content
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    
    results = {"success": [], "failed": []}
    
    print(f"\n🌐 Opening {len(urls)} URLs in browser...")
    print(f"   Output directory: {output_dir}")
    print(f"   Mode: {'headless' if headless else 'visible browser'}")
    print(f"   Delay after load: {delay}s")
    print()
    
    with sync_playwright() as p:
        # Launch browser (visible by default so you can see/interact)
        browser = p.chromium.launch(
            headless=headless,
            slow_mo=100,  # Slight slowdown for stability
        )
        
        # Create a context with realistic settings
        context = browser.new_context(
            viewport={"width": 1920, "height": 1080},
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            locale="en-US",
        )
        
        # Process each URL
        for i, url in enumerate(urls, 1):
            print(f"[{i}/{len(urls)}] {url[:70]}{'...' if len(url) > 70 else ''}")
            
            filename = sanitize_filename(url, i)
            filepath = output_dir / filename
            
            try:
                # Open new tab
                page = context.new_page()
                
                # Navigate to URL
                page.goto(url, wait_until="domcontentloaded", timeout=30000)
                
                # Wait for network to be mostly idle (dynamic content)
                try:
                    page.wait_for_load_state("networkidle", timeout=10000)
                except PlaywrightTimeout:
                    pass  # Some pages never go idle, that's okay
                
                # Additional delay for JS rendering
                time.sleep(delay)
                
                # Get the full HTML
                html = page.content()
                
                # Save to file
                filepath.write_text(html, encoding="utf-8")
                
                print(f"   ✅ Saved: {filename} ({len(html):,} bytes)")
                results["success"].append((url, filepath))
                
                # Close the tab
                page.close()
                
            except Exception as e:
                print(f"   ❌ Failed: {e}")
                results["failed"].append((url, str(e)))
            
            # Small delay between pages to be polite
            if i < len(urls):
                time.sleep(1)
        
        browser.close()
    
    # Summary
    print(f"\n{'='*50}")
    print(f"✨ Done!")
    print(f"   Saved: {len(results['success'])}/{len(urls)} pages")
    print(f"   Output: {output_dir.absolute()}")
    
    if results["failed"]:
        print(f"\n⚠️  Failed URLs ({len(results['failed'])}):")
        for url, error in results["failed"]:
            print(f"   - {url[:50]}... : {error[:50]}")
    
    # Write a manifest file
    manifest_path = output_dir / "_manifest.txt"
    with open(manifest_path, "w") as f:
        f.write("# URL to filename mapping\n")
        f.write(f"# Generated: {time.strftime('%Y-%m-%d %H:%M:%S')}\n\n")
        for url, filepath in results["success"]:
            f.write(f"{filepath.name}\t{url}\n")
        if results["failed"]:
            f.write("\n# Failed URLs:\n")
            for url, error in results["failed"]:
                f.write(f"# FAILED: {url} - {error}\n")
    
    print(f"\n📋 Manifest saved: {manifest_path}")
    
    return results


def main():
    parser = argparse.ArgumentParser(
        description="Open URLs in a browser and save the HTML"
    )
    parser.add_argument(
        "input_file",
        help="Text file with one URL per line"
    )
    parser.add_argument(
        "-o", "--output-dir",
        default="./html_pages",
        help="Directory to save HTML files (default: ./html_pages)"
    )
    parser.add_argument(
        "--headless",
        action="store_true",
        help="Run browser without GUI (faster, but you can't interact)"
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=2.0,
        help="Seconds to wait after page load for dynamic content (default: 2.0)"
    )
    
    args = parser.parse_args()
    
    # Read URLs
    try:
        with open(args.input_file, "r") as f:
            urls = [line.strip() for line in f if line.strip() and not line.startswith("#")]
    except FileNotFoundError:
        print(f"❌ Error: File not found: {args.input_file}")
        sys.exit(1)
    
    if not urls:
        print("❌ Error: No URLs found in input file")
        sys.exit(1)
    
    print(f"📋 Loaded {len(urls)} URLs from {args.input_file}")
    
    # Process URLs
    save_pages(
        urls=urls,
        output_dir=Path(args.output_dir),
        headless=args.headless,
        delay=args.delay,
    )


if __name__ == "__main__":
    main()

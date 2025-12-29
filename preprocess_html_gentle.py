#!/usr/bin/env python3
"""
Gentle HTML Preprocessor
========================
Removes scripts, styles, and boilerplate while preserving content structure.
Lets the LLM do the intelligent extraction rather than pre-parsing.

Usage:
    python preprocess_html_gentle.py ./html_pages --output ./cleaned

Requirements:
    pip install beautifulsoup4 lxml
"""

import argparse
import json
import re
import sys
from pathlib import Path

from bs4 import BeautifulSoup, Comment, NavigableString


def extract_json_ld(soup) -> list:
    """Extract JSON-LD before we remove script tags"""
    results = []
    for script in soup.find_all('script', type='application/ld+json'):
        try:
            if script.string:
                data = json.loads(script.string)
                results.append(data)
        except json.JSONDecodeError:
            continue
    return results


def extract_meta_tags(soup) -> dict:
    """Extract key meta tags before cleanup"""
    meta = {}
    for tag in soup.find_all('meta'):
        name = tag.get('name', '').lower()
        prop = tag.get('property', '').lower()
        content = tag.get('content', '')
        
        if not content:
            continue
        
        key = name or prop
        # Keep useful meta tags
        if key in ['description', 'keywords', 'author', 'robots']:
            meta[key] = content
        elif key.startswith(('og:', 'twitter:', 'product:')):
            meta[key] = content
    
    return meta


def clean_html_gentle(html: str, base_url: str = '') -> dict:
    """
    Gently clean HTML: remove junk, keep structure.
    Returns dict with preserved metadata + cleaned HTML.
    """
    soup = BeautifulSoup(html, 'lxml')
    
    # === PHASE 1: Extract metadata before removing tags ===
    json_ld = extract_json_ld(soup)
    meta_tags = extract_meta_tags(soup)
    page_title = soup.title.get_text(strip=True) if soup.title else ''
    
    # === PHASE 2: Remove non-content elements ===
    
    # Remove script and style tags
    for tag in soup.find_all(['script', 'style', 'noscript']):
        tag.decompose()
    
    # Remove link tags (CSS, preload, etc.)
    for tag in soup.find_all('link'):
        tag.decompose()
    
    # Remove HTML comments
    for comment in soup.find_all(string=lambda text: isinstance(text, Comment)):
        comment.extract()
    
    # Remove SVG, iframe, canvas, video, audio (usually not product content)
    for tag in soup.find_all(['svg', 'iframe', 'canvas', 'video', 'audio', 'source']):
        tag.decompose()
    
    # Remove form elements (search bars, login forms, etc.)
    for tag in soup.find_all(['form', 'input', 'button', 'select', 'textarea']):
        # Keep if it looks like a product option selector
        parent_classes = ' '.join(tag.parent.get('class', [])) if tag.parent else ''
        if 'product' not in parent_classes.lower() and 'option' not in parent_classes.lower():
            tag.decompose()
    
    # Remove hidden elements
    for tag in soup.find_all(style=re.compile(r'display:\s*none|visibility:\s*hidden', re.I)):
        tag.decompose()
    for tag in soup.find_all(attrs={'hidden': True}):
        tag.decompose()
    for tag in soup.find_all(attrs={'aria-hidden': 'true'}):
        # Keep if it has meaningful content (some sites hide product details this way)
        if not tag.get_text(strip=True):
            tag.decompose()
    
    # === PHASE 3: Remove boilerplate sections ===
    
    # Common navigation/boilerplate IDs and classes
    boilerplate_patterns = [
        # Navigation
        r'^nav$', r'^navigation', r'^header$', r'^site-header', r'^masthead',
        r'^menu', r'^top-bar', r'^navbar', r'skip-to',
        # Footer
        r'^footer', r'^site-footer', r'^colophon', r'copyright',
        # Sidebars
        r'^sidebar', r'^aside', r'^widget',
        # Ads and promotions
        r'^ad-', r'^ads', r'^advertisement', r'^promo-', r'^banner',
        r'sponsored', r'recommendation', r'also-bought', r'also-viewed',
        # Modals and popups
        r'^modal', r'^popup', r'^overlay', r'^dialog', r'cookie',
        # Social
        r'social', r'share', r'facebook', r'twitter', r'pinterest',
        # Other
        r'breadcrumb', r'^search', r'newsletter', r'subscribe',
        r'recently-viewed', r'browsing-history',
    ]
    
    pattern_regex = re.compile('|'.join(boilerplate_patterns), re.I)
    
    # Remove by ID
    for tag in soup.find_all(id=pattern_regex):
        tag.decompose()
    
    # Remove by class (check each class individually)
    # Use list() to avoid modification during iteration
    for tag in list(soup.find_all(class_=True)):
        if tag.decomposed if hasattr(tag, 'decomposed') else tag.parent is None:
            continue
        classes = tag.get('class', [])
        if classes and any(pattern_regex.search(c) for c in classes):
            # Don't remove if it's a product-related section
            all_classes = ' '.join(classes).lower()
            if 'product' not in all_classes and 'detail' not in all_classes:
                tag.decompose()
    
    # Remove common boilerplate tags
    for tag in soup.find_all(['nav', 'footer', 'aside', 'header']):
        # Keep header if it contains the product title (some sites do this)
        if tag.name == 'header':
            text = tag.get_text(strip=True)
            if len(text) > 200:  # Likely has real content
                continue
        tag.decompose()
    
    # === PHASE 4: Clean up attributes (reduce noise) ===
    
    # Attributes to keep (useful for extraction)
    keep_attrs = {
        'href', 'src', 'alt', 'title', 'content', 'name', 'property',
        'data-price', 'data-product', 'data-sku', 'data-name', 'data-brand',
        'data-src', 'data-lazy-src', 'data-image', 'data-zoom',
        'data-a-dynamic-image',  # Amazon
        'itemprop', 'itemtype', 'itemscope',  # Microdata
        'class', 'id',  # Keep for context
    }
    
    for tag in list(soup.find_all(True)):
        if tag.parent is None:  # Skip decomposed tags
            continue
        # Get all attributes
        attrs_to_remove = []
        for attr in list(tag.attrs.keys()):
            attr_lower = attr.lower()
            # Keep if in whitelist or starts with data- and looks useful
            if attr_lower not in keep_attrs:
                if attr_lower.startswith('data-'):
                    # Keep data attributes that might have product info
                    if any(kw in attr_lower for kw in ['price', 'product', 'sku', 'name', 'brand', 'image', 'src']):
                        continue
                attrs_to_remove.append(attr)
        
        for attr in attrs_to_remove:
            del tag[attr]
    
    # === PHASE 5: Remove empty containers ===
    
    def remove_empty(soup):
        """Remove empty tags recursively"""
        changed = True
        while changed:
            changed = False
            for tag in list(soup.find_all(True)):
                if tag.parent is None:  # Skip decomposed
                    continue
                # Skip self-closing tags
                if tag.name in ['img', 'br', 'hr', 'meta', 'link', 'input']:
                    continue
                # Remove if no content and no meaningful children
                if not tag.get_text(strip=True):
                    # Check for images
                    if not tag.find('img'):
                        tag.decompose()
                        changed = True
    
    remove_empty(soup)
    
    # === PHASE 6: Simplify whitespace ===
    
    # Get the cleaned HTML
    cleaned_html = str(soup)
    
    # Collapse multiple whitespace/newlines
    cleaned_html = re.sub(r'\n\s*\n', '\n\n', cleaned_html)
    cleaned_html = re.sub(r'[ \t]+', ' ', cleaned_html)
    cleaned_html = re.sub(r'\n{3,}', '\n\n', cleaned_html)
    
    # === BUILD OUTPUT ===
    
    result = {
        'url': base_url,
        'page_title': page_title,
        'meta': meta_tags,
        'json_ld': json_ld,
        'html': cleaned_html.strip(),
    }
    
    return result


def process_file(filepath: Path, url: str = '') -> dict:
    """Process a single HTML file"""
    with open(filepath, 'r', encoding='utf-8', errors='ignore') as f:
        html = f.read()
    
    return clean_html_gentle(html, url)


def process_directory(input_dir: Path, output_dir: Path, manifest_path: Path = None, output_format: str = 'json'):
    """Process all HTML files in a directory"""
    output_dir.mkdir(parents=True, exist_ok=True)
    
    # Load manifest if available
    url_map = {}
    if manifest_path and manifest_path.exists():
        with open(manifest_path) as f:
            for line in f:
                if line.startswith('#') or '\t' not in line:
                    continue
                filename, url = line.strip().split('\t', 1)
                url_map[filename] = url
    
    html_files = list(input_dir.glob('*.html'))
    print(f"\n📂 Processing {len(html_files)} HTML files (gentle mode)...")
    print(f"   Input: {input_dir}")
    print(f"   Output: {output_dir}")
    print(f"   Format: {output_format}")
    print()
    
    total_original = 0
    total_cleaned = 0
    
    for filepath in sorted(html_files):
        if filepath.name.startswith('_'):
            continue
        
        url = url_map.get(filepath.name, '')
        
        original_size = filepath.stat().st_size
        total_original += original_size
        
        # Process
        result = process_file(filepath, url)
        
        # Save based on format
        if output_format == 'json':
            output_path = output_dir / (filepath.stem + '.json')
            output_content = json.dumps(result, indent=2, ensure_ascii=False)
        elif output_format == 'html':
            output_path = output_dir / filepath.name
            # Prepend metadata as HTML comments
            meta_comment = f"""<!--
URL: {result['url']}
Title: {result['page_title']}
Meta: {json.dumps(result['meta'])}
JSON-LD: {json.dumps(result['json_ld'])}
-->
"""
            output_content = meta_comment + result['html']
        else:  # txt - just the HTML part
            output_path = output_dir / (filepath.stem + '.txt')
            output_content = f"URL: {result['url']}\nTitle: {result['page_title']}\n\n{result['html']}"
        
        with open(output_path, 'w', encoding='utf-8') as f:
            f.write(output_content)
        
        cleaned_size = len(output_content)
        total_cleaned += cleaned_size
        
        reduction = 100 * (1 - cleaned_size / original_size) if original_size > 0 else 0
        print(f"  ✅ {filepath.name}")
        print(f"     {original_size/1024:.0f} KB → {cleaned_size/1024:.1f} KB ({reduction:.0f}% reduction)")
    
    print()
    print("=" * 60)
    print(f"Total: {total_original/1024/1024:.1f} MB → {total_cleaned/1024:.0f} KB")
    print(f"Overall reduction: {100*(1-total_cleaned/total_original):.1f}%")
    print("=" * 60)


def main():
    parser = argparse.ArgumentParser(
        description="Gently preprocess HTML files - removes junk, keeps structure"
    )
    parser.add_argument(
        "input_dir",
        help="Directory containing HTML files"
    )
    parser.add_argument(
        "-o", "--output",
        default="./cleaned_gentle",
        help="Output directory (default: ./cleaned_gentle)"
    )
    parser.add_argument(
        "-m", "--manifest",
        help="Path to manifest file mapping filenames to URLs"
    )
    parser.add_argument(
        "-f", "--format",
        choices=['json', 'html', 'txt'],
        default='json',
        help="Output format: json (default), html, or txt"
    )
    
    args = parser.parse_args()
    
    input_dir = Path(args.input_dir)
    if not input_dir.exists():
        print(f"❌ Error: Directory not found: {input_dir}")
        sys.exit(1)
    
    manifest = Path(args.manifest) if args.manifest else input_dir / '_manifest.txt'
    
    process_directory(
        input_dir=input_dir,
        output_dir=Path(args.output),
        manifest_path=manifest,
        output_format=args.format,
    )


if __name__ == "__main__":
    main()

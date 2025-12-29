#!/usr/bin/env python3
"""
HTML Preprocessor for Product Extraction
=========================================
Strips HTML files down to just product-relevant content before sending to Claude.
Reduces file sizes by ~99% while preserving all data needed for extraction.

Usage:
    python preprocess_html.py ./html_pages --output ./cleaned

Requirements:
    pip install beautifulsoup4 lxml
"""

import argparse
import json
import os
import re
import sys
from pathlib import Path
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Comment


def extract_json_ld(soup) -> list[dict]:
    """Extract and parse JSON-LD structured data"""
    results = []
    for script in soup.find_all('script', type='application/ld+json'):
        try:
            if script.string:
                data = json.loads(script.string)
                if isinstance(data, list):
                    results.extend(data)
                else:
                    results.append(data)
        except json.JSONDecodeError:
            continue
    return results


def extract_meta_tags(soup) -> dict:
    """Extract relevant meta tags"""
    meta = {}
    
    # Standard meta tags
    for tag in soup.find_all('meta'):
        name = tag.get('name', '').lower()
        prop = tag.get('property', '').lower()
        content = tag.get('content', '')
        
        if not content:
            continue
            
        key = name or prop
        if key in ['description', 'keywords', 'author', 'brand']:
            meta[key] = content
        elif key.startswith('og:'):
            meta[key] = content
        elif key.startswith('twitter:'):
            meta[key] = content
        elif key.startswith('product:'):
            meta[key] = content
    
    return meta


def extract_microdata(soup) -> list[dict]:
    """Extract schema.org microdata (itemscope/itemprop)"""
    items = []
    
    for element in soup.find_all(itemscope=True):
        item = {'type': element.get('itemtype', 'Unknown')}
        
        for prop in element.find_all(itemprop=True):
            prop_name = prop.get('itemprop')
            
            # Get value based on element type
            if prop.name == 'meta':
                value = prop.get('content', '')
            elif prop.name == 'link':
                value = prop.get('href', '')
            elif prop.name == 'img':
                value = prop.get('src', '')
            elif prop.name in ['time', 'data']:
                value = prop.get('datetime', '') or prop.get('value', '') or prop.get_text(strip=True)
            else:
                value = prop.get_text(strip=True)
            
            if value:
                item[prop_name] = value
        
        if len(item) > 1:  # Has more than just 'type'
            items.append(item)
    
    return items


def extract_prices(soup, text_content: str) -> list[dict]:
    """Extract price candidates"""
    prices = []
    seen = set()
    
    # From JSON-LD
    for ld in extract_json_ld(soup):
        if isinstance(ld, dict):
            offers = ld.get('offers', {})
            if isinstance(offers, dict):
                price = offers.get('price')
                currency = offers.get('priceCurrency', 'USD')
                if price:
                    key = f"{price}_{currency}"
                    if key not in seen:
                        prices.append({'value': str(price), 'currency': currency, 'source': 'json-ld'})
                        seen.add(key)
            elif isinstance(offers, list):
                for offer in offers:
                    price = offer.get('price')
                    currency = offer.get('priceCurrency', 'USD')
                    if price:
                        key = f"{price}_{currency}"
                        if key not in seen:
                            prices.append({'value': str(price), 'currency': currency, 'source': 'json-ld'})
                            seen.add(key)
    
    # From microdata
    for item in extract_microdata(soup):
        if 'price' in item:
            price = item['price']
            if price not in seen:
                prices.append({'value': price, 'currency': item.get('priceCurrency', 'USD'), 'source': 'microdata'})
                seen.add(price)
    
    # From DOM patterns
    price_patterns = [
        (r'data-price=["\']?([\d,.]+)', 'data-attr'),
        (r'class="[^"]*price[^"]*"[^>]*>\s*\$?([\d,.]+)', 'css-class'),
    ]
    
    for pattern, source in price_patterns:
        for match in re.finditer(pattern, str(soup), re.I):
            val = match.group(1)
            if val not in seen and len(val) < 15:
                prices.append({'value': val, 'source': source})
                seen.add(val)
    
    # From visible text - look for dollar amounts
    for match in re.finditer(r'\$\s*([\d,]+\.?\d{0,2})', text_content):
        val = match.group(1).replace(',', '')
        if val not in seen and 0.01 < float(val) < 100000:
            prices.append({'value': val, 'source': 'text'})
            seen.add(val)
    
    return prices[:10]


def extract_images(soup, base_url: str = '') -> list[dict]:
    """Extract product images"""
    images = []
    seen = set()
    
    skip_patterns = [
        r'logo', r'icon', r'favicon', r'sprite', r'pixel', r'tracking',
        r'avatar', r'badge', r'button', r'banner', r'advertisement',
        r'social', r'facebook', r'twitter', r'pinterest', r'instagram',
        r'loading', r'spinner', r'placeholder', r'blank', r'transparent',
        r'1x1', r'\.gif$', r'\.svg$'
    ]
    
    def is_valid_image(url):
        if not url or url.startswith('data:'):
            return False
        if any(re.search(p, url, re.I) for p in skip_patterns):
            return False
        if not re.search(r'\.(jpg|jpeg|png|webp)(\?|$|#|_)', url, re.I):
            return False
        return True
    
    def add_image(url, alt='', source=''):
        if url in seen or not is_valid_image(url):
            return
        # Resolve relative URLs
        if base_url and not url.startswith(('http://', 'https://', '//')):
            url = urljoin(base_url, url)
        seen.add(url)
        images.append({'url': url, 'alt': alt, 'source': source})
    
    # From JSON-LD
    for ld in extract_json_ld(soup):
        if isinstance(ld, dict):
            img = ld.get('image')
            if isinstance(img, str):
                add_image(img, source='json-ld')
            elif isinstance(img, list):
                for i in img:
                    add_image(i if isinstance(i, str) else i.get('url', ''), source='json-ld')
            elif isinstance(img, dict):
                add_image(img.get('url', ''), source='json-ld')
    
    # From OG tags
    meta = extract_meta_tags(soup)
    if 'og:image' in meta:
        add_image(meta['og:image'], source='og:image')
    
    # From high-priority data attributes
    for attr in ['data-src', 'data-lazy-src', 'data-hi-res', 'data-zoom-image', 'data-large']:
        for el in soup.find_all(attrs={attr: True}):
            add_image(el[attr], source=f'attr:{attr}')
    
    # Amazon-specific: data-a-dynamic-image contains JSON
    for el in soup.find_all(attrs={'data-a-dynamic-image': True}):
        try:
            data = json.loads(el['data-a-dynamic-image'].replace('&quot;', '"'))
            # Keys are URLs, values are [width, height]
            sorted_urls = sorted(data.items(), key=lambda x: x[1][0] * x[1][1] if isinstance(x[1], list) else 0, reverse=True)
            for url, _ in sorted_urls[:3]:
                add_image(url, source='amazon-dynamic')
        except:
            pass
    
    # From img tags with product-related context
    for img in soup.find_all('img'):
        src = img.get('src', '') or img.get('data-src', '')
        alt = img.get('alt', '')
        
        # Prioritize images in product containers
        parent_classes = ' '.join(img.parent.get('class', []) if img.parent else [])
        is_product_context = any(kw in parent_classes.lower() for kw in ['product', 'gallery', 'main', 'hero'])
        
        add_image(src, alt=alt, source='img' + ('-product' if is_product_context else ''))
    
    return images[:20]


def extract_text_content(soup) -> dict:
    """Extract relevant text content"""
    content = {}
    
    # Title
    title = soup.find('title')
    if title:
        content['page_title'] = title.get_text(strip=True)
    
    # H1
    h1 = soup.find('h1')
    if h1:
        content['h1'] = h1.get_text(strip=True)
    
    # Product title patterns
    for selector in ['#productTitle', '#title', '.product-title', '.product-name', '[data-testid="product-title"]']:
        el = soup.select_one(selector)
        if el:
            content['product_title'] = el.get_text(strip=True)
            break
    
    # Description
    meta = extract_meta_tags(soup)
    if 'description' in meta:
        content['meta_description'] = meta['description']
    if 'og:description' in meta:
        content['og_description'] = meta['og:description']
    
    # Feature bullets
    features = []
    for selector in ['#feature-bullets li', '.a-unordered-list.a-vertical li', '[data-testid="product-features"] li', '.product-features li']:
        for li in soup.select(selector)[:10]:
            text = li.get_text(strip=True)
            if text and len(text) > 5:
                features.append(text)
    if features:
        content['features'] = features[:8]
    
    # Product description
    for selector in ['#productDescription', '.product-description', '#descriptionAndDetails', '[data-testid="product-description"]']:
        el = soup.select_one(selector)
        if el:
            text = el.get_text(strip=True)[:2000]
            if len(text) > 50:
                content['description'] = text
                break
    
    # Specs/details table
    specs = {}
    for table in soup.select('table'):
        for row in table.select('tr'):
            cells = row.select('td, th')
            if len(cells) >= 2:
                key = cells[0].get_text(strip=True)
                val = cells[1].get_text(strip=True)
                if key and val and len(key) < 50 and len(val) < 200:
                    specs[key] = val
    if specs:
        content['specs'] = dict(list(specs.items())[:15])
    
    # Brand
    for selector in ['#bylineInfo', '.brand', '[data-testid="brand"]', 'a[href*="brand"]']:
        el = soup.select_one(selector)
        if el:
            brand = el.get_text(strip=True)
            if brand and len(brand) < 100:
                content['brand'] = brand
                break
    
    # Rating
    for selector in ['[data-testid="rating"]', '.a-icon-star', '#averageCustomerReviews', '.rating']:
        el = soup.select_one(selector)
        if el:
            text = el.get_text(strip=True)
            match = re.search(r'([\d.]+)\s*(?:out of|\/)\s*5', text)
            if match:
                content['rating'] = match.group(1)
                break
    
    # Review count
    for selector in ['#acrCustomerReviewText', '[data-testid="review-count"]', '.review-count']:
        el = soup.select_one(selector)
        if el:
            text = el.get_text(strip=True)
            match = re.search(r'([\d,]+)\s*(?:rating|review|customer)', text, re.I)
            if match:
                content['review_count'] = match.group(1).replace(',', '')
                break
    
    return content


def preprocess_html(html: str, url: str = '') -> dict:
    """
    Extract all product-relevant data from HTML into a clean structure.
    """
    soup = BeautifulSoup(html, 'lxml')
    
    # Get text content for price extraction
    text_content = soup.get_text()
    
    result = {
        'url': url,
        'json_ld': extract_json_ld(soup),
        'meta': extract_meta_tags(soup),
        'microdata': extract_microdata(soup),
        'prices': extract_prices(soup, text_content),
        'images': extract_images(soup, url),
        'content': extract_text_content(soup),
    }
    
    return result


def process_directory(input_dir: Path, output_dir: Path, manifest_path: Path = None):
    """Process all HTML files in a directory"""
    output_dir.mkdir(parents=True, exist_ok=True)
    
    # Load manifest if available (maps filenames to URLs)
    url_map = {}
    if manifest_path and manifest_path.exists():
        with open(manifest_path) as f:
            for line in f:
                if line.startswith('#') or '\t' not in line:
                    continue
                filename, url = line.strip().split('\t', 1)
                url_map[filename] = url
    
    html_files = list(input_dir.glob('*.html'))
    print(f"\n📂 Processing {len(html_files)} HTML files...")
    print(f"   Input: {input_dir}")
    print(f"   Output: {output_dir}")
    print()
    
    total_original = 0
    total_cleaned = 0
    
    for filepath in sorted(html_files):
        if filepath.name.startswith('_'):
            continue
            
        url = url_map.get(filepath.name, '')
        
        with open(filepath, 'r', encoding='utf-8', errors='ignore') as f:
            html = f.read()
        
        original_size = len(html)
        total_original += original_size
        
        # Extract product data
        data = preprocess_html(html, url)
        
        # Save as JSON
        output_path = output_dir / (filepath.stem + '.json')
        output_json = json.dumps(data, indent=2, ensure_ascii=False)
        
        with open(output_path, 'w', encoding='utf-8') as f:
            f.write(output_json)
        
        cleaned_size = len(output_json)
        total_cleaned += cleaned_size
        
        reduction = 100 * (1 - cleaned_size / original_size)
        print(f"  ✅ {filepath.name}")
        print(f"     {original_size/1024:.0f} KB → {cleaned_size/1024:.1f} KB ({reduction:.0f}% reduction)")
    
    print()
    print("=" * 60)
    print(f"Total: {total_original/1024/1024:.1f} MB → {total_cleaned/1024:.0f} KB")
    print(f"Overall reduction: {100*(1-total_cleaned/total_original):.1f}%")
    print("=" * 60)


def main():
    parser = argparse.ArgumentParser(
        description="Preprocess HTML files for product extraction"
    )
    parser.add_argument(
        "input_dir",
        help="Directory containing HTML files"
    )
    parser.add_argument(
        "-o", "--output",
        default="./cleaned",
        help="Output directory for cleaned JSON files (default: ./cleaned)"
    )
    parser.add_argument(
        "-m", "--manifest",
        help="Path to manifest file mapping filenames to URLs"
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
    )


if __name__ == "__main__":
    main()

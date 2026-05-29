import logging
from typing import List, Optional
from playwright.sync_api import sync_playwright, Page, Browser
from dataclasses import dataclass, asdict
import pandas as pd
import argparse
import platform
import time
import os

@dataclass
class Place:
    name: str = ""
    address: str = ""
    website: str = ""
    phone_number: str = ""
    reviews_count: Optional[int] = None
    reviews_average: Optional[float] = None
    store_shopping: str = "No"
    in_store_pickup: str = "No"
    store_delivery: str = "No"
    place_type: str = ""
    opens_at: str = ""
    introduction: str = ""


def setup_logging():
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(levelname)s - %(message)s',
    )


def extract_text(page: Page, xpath: str) -> str:
    """Safely extract text from an element located by XPath."""
    try:
        locator = page.locator(xpath)
        if locator.count() > 0:
            return locator.first.inner_text()
    except Exception as e:
        logging.debug(f"Failed to extract text for xpath {xpath}: {e}")
    return ""


def extract_place(page: Page) -> Place:
    """Extract all available place details from the currently open place panel."""
    # XPaths for place detail fields
    name_xpath = '//div[contains(@class,"TIHn2")]//h1[contains(@class,"DUwDvf")]'
    address_xpath = '//button[@data-item-id="address"]//div[contains(@class, "fontBodyMedium")]'
    website_xpath = '//a[@data-item-id="authority"]//div[contains(@class, "fontBodyMedium")]'
    phone_number_xpath = '//button[contains(@data-item-id, "phone:tel:")]//div[contains(@class, "fontBodyMedium")]'
    reviews_count_xpath = '//div[contains(@class,"TIHn2")]//div[contains(@class,"fontBodyMedium")]//span//span//span[@aria-label]'
    reviews_average_xpath = '//div[contains(@class,"TIHn2")]//div[contains(@class,"fontBodyMedium")]//span[@aria-hidden]'
    info1 = '//div[@class="LTs0Rc"][1]'
    info2 = '//div[@class="LTs0Rc"][2]'
    info3 = '//div[@class="LTs0Rc"][3]'
    opens_at_xpath = '//button[contains(@data-item-id, "oh")]//div[contains(@class, "fontBodyMedium")]'
    opens_at_xpath2 = '//div[contains(@class,"MkV9")]//span[contains(@class,"ZDu9vd")]//span[2]'
    place_type_xpath = '//div[contains(@class,"LBgpqf")]//button[contains(@class,"DkEaL")]'
    intro_xpath = '//div[contains(@class,"WeS02d")]//div[contains(@class,"PYvSYb")]'

    place = Place()
    place.name = extract_text(page, name_xpath)
    place.address = extract_text(page, address_xpath)
    place.website = extract_text(page, website_xpath)
    place.phone_number = extract_text(page, phone_number_xpath)
    place.place_type = extract_text(page, place_type_xpath)
    place.introduction = extract_text(page, intro_xpath) or "None Found"

    # Reviews Count
    reviews_count_raw = extract_text(page, reviews_count_xpath)
    if reviews_count_raw:
        try:
            temp = reviews_count_raw.replace('\xa0', '').replace('(', '').replace(')', '').replace(',', '').replace('.', '')
            place.reviews_count = int(temp)
        except Exception as e:
            logging.warning(f"Failed to parse reviews count '{reviews_count_raw}': {e}")

    # Reviews Average
    reviews_avg_raw = extract_text(page, reviews_average_xpath)
    if reviews_avg_raw:
        try:
            temp = reviews_avg_raw.strip().replace(' ', '').replace(',', '.')
            place.reviews_average = float(temp)
        except Exception as e:
            logging.warning(f"Failed to parse reviews average '{reviews_avg_raw}': {e}")

    # Store Info (shopping, pickup, delivery)
    for info_xpath in [info1, info2, info3]:
        info_raw = extract_text(page, info_xpath)
        if info_raw:
            parts = info_raw.split('\u00b7')  # split on ·
            if len(parts) > 1:
                check = parts[1].replace("\n", "").lower()
                if 'shop' in check:
                    place.store_shopping = "Yes"
                if 'pickup' in check:
                    place.in_store_pickup = "Yes"
                if 'delivery' in check:
                    place.store_delivery = "Yes"

    # Opens At
    opens_at_raw = extract_text(page, opens_at_xpath)
    if opens_at_raw:
        opens = opens_at_raw.split('\u22c5')  # split on ⋅
        if len(opens) > 1:
            place.opens_at = opens[1].strip().replace("\u202f", "")
        else:
            place.opens_at = opens_at_raw.strip().replace("\u202f", "")
    else:
        opens_at2_raw = extract_text(page, opens_at_xpath2)
        if opens_at2_raw:
            opens = opens_at2_raw.split('\u22c5')
            if len(opens) > 1:
                place.opens_at = opens[1].strip().replace("\u202f", "")
            else:
                place.opens_at = opens_at2_raw.strip().replace("\u202f", "")

    return place


def scroll_listing_panel(page: Page, total: int, max_retries: int = 5) -> int:
    """Scroll the results panel until we have enough listings or reach the end."""
    previously_counted = 0
    retries = 0

    while True:
        page.mouse.wheel(0, 10000)
        page.wait_for_timeout(2000)

        try:
            page.wait_for_selector(
                '//a[contains(@href, "https://www.google.com/maps/place")]',
                timeout=5000
            )
        except Exception:
            pass

        found = page.locator('//a[contains(@href, "https://www.google.com/maps/place")]').count()
        logging.info(f"Currently Found: {found}")

        if found >= total:
            logging.info(f"Reached target of {total} listings.")
            break

        if found == previously_counted:
            retries += 1
            if retries >= max_retries:
                logging.info(f"No new results after {max_retries} scroll attempts. Total available: {found}")
                break
        else:
            retries = 0

        previously_counted = found

    return found


def scrape_places(search_for: str, total: int, headless: bool = True) -> List[Place]:
    """Main scraping function: searches Google Maps and extracts place details."""
    setup_logging()
    places: List[Place] = []

    with sync_playwright() as p:
        # Launch browser
        launch_args = {
            "headless": headless,
            "args": [
                "--no-sandbox",
                "--disable-dev-shm-usage",
                "--disable-blink-features=AutomationControlled",
            ]
        }

        if platform.system() == "Windows" and not headless:
            chrome_path = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
            if os.path.exists(chrome_path):
                launch_args["executable_path"] = chrome_path

        browser: Browser = p.chromium.launch(**launch_args)
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                       "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
            viewport={"width": 1920, "height": 1080},
            locale="en-US",
        )
        page = context.new_page()

        try:
            logging.info(f"Searching Google Maps for: '{search_for}' (target: {total} results)")
            page.goto("https://www.google.com/maps", timeout=60000)
            page.wait_for_timeout(2000)

            # Accept cookies if prompted (common in EU)
            try:
                accept_btn = page.locator('button:has-text("Accept all")')
                if accept_btn.count() > 0:
                    accept_btn.first.click()
                    page.wait_for_timeout(1000)
            except Exception:
                pass

            # Perform search
            search_box = page.locator('input[name="q"], #searchboxinput')
            search_box.first.fill(search_for)
            page.keyboard.press("Enter")
            page.wait_for_timeout(3000)

            # Wait for search results
            try:
                page.wait_for_selector(
                    '//a[contains(@href, "https://www.google.com/maps/place")]',
                    timeout=15000
                )
            except Exception:
                logging.error("No search results found. Check your search query.")
                return places

            # Scroll to load more results
            page.hover('//a[contains(@href, "https://www.google.com/maps/place")]')
            scroll_listing_panel(page, total)

            # Collect listings
            listings = page.locator('//a[contains(@href, "https://www.google.com/maps/place")]').all()[:total]
            listings = [listing.locator("xpath=..") for listing in listings]
            logging.info(f"Total listings to process: {len(listings)}")

            for idx, listing in enumerate(listings):
                try:
                    listing.click()
                    page.wait_for_timeout(500)

                    # Wait for the detail panel to load
                    page.wait_for_selector(
                        '//div[contains(@class,"TIHn2")]//h1[contains(@class,"DUwDvf")]',
                        timeout=10000
                    )
                    page.wait_for_timeout(1500)  # Allow details to fully render

                    place = extract_place(page)
                    if place.name:
                        places.append(place)
                        logging.info(f"[{idx+1}/{len(listings)}] Scraped: {place.name}")
                    else:
                        logging.warning(f"[{idx+1}/{len(listings)}] No name found, skipping.")
                except Exception as e:
                    logging.warning(f"[{idx+1}/{len(listings)}] Failed to extract listing: {e}")

        except Exception as e:
            logging.error(f"Scraping failed: {e}")
        finally:
            context.close()
            browser.close()

    logging.info(f"Scraping complete. Total places extracted: {len(places)}")
    return places


def save_places_to_csv(places: List[Place], output_path: str = "result.csv", append: bool = False):
    """Save extracted places to a CSV file."""
    if not places:
        logging.warning("No data to save. No places were extracted.")
        return

    df = pd.DataFrame([asdict(place) for place in places])

    # Remove columns where all values are the same (uninformative)
    cols_to_drop = [col for col in df.columns if df[col].nunique() <= 1 and col != 'name']
    if cols_to_drop:
        df.drop(columns=cols_to_drop, inplace=True)
        logging.info(f"Dropped uniform columns: {cols_to_drop}")

    file_exists = os.path.isfile(output_path)
    mode = "a" if append else "w"
    header = not (append and file_exists)
    df.to_csv(output_path, index=False, mode=mode, header=header)
    logging.info(f"Saved {len(df)} places to '{output_path}' (append={append})")


def main():
    parser = argparse.ArgumentParser(
        description="Google Maps Scraper - Extract business info from Google Maps"
    )
    parser.add_argument("-s", "--search", type=str,
                        default="turkish stores in toronto Canada",
                        help="Search query for Google Maps")
    parser.add_argument("-t", "--total", type=int, default=5,
                        help="Total number of results to scrape (default: 5)")
    parser.add_argument("-o", "--output", type=str, default="result.csv",
                        help="Output CSV file path (default: result.csv)")
    parser.add_argument("--append", action="store_true",
                        help="Append results to the output file instead of overwriting")
    parser.add_argument("--headless", action="store_true", default=True,
                        help="Run browser in headless mode (default: True)")
    parser.add_argument("--no-headless", action="store_true",
                        help="Run browser with visible UI (non-headless)")

    args = parser.parse_args()

    headless = not args.no_headless

    logging.info("=" * 60)
    logging.info("Google Maps Scraper")
    logging.info(f"  Search: {args.search}")
    logging.info(f"  Target: {args.total} results")
    logging.info(f"  Output: {args.output}")
    logging.info(f"  Headless: {headless}")
    logging.info("=" * 60)

    places = scrape_places(args.search, args.total, headless=headless)
    save_places_to_csv(places, args.output, append=args.append)


if __name__ == "__main__":
    main()

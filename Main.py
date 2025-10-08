# ------------------------------------------------------------
# SCC Accredited Organizations Scraper (Pagination + Contacts)
# ------------------------------------------------------------
# Install deps once:
#   py -3.13 -m pip install selenium webdriver-manager pandas
# ------------------------------------------------------------

import os
import re
import time
from datetime import datetime
from urllib.parse import urlparse

import pandas as pd
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from webdriver_manager.chrome import ChromeDriverManager
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC

START_URL = "https://scc-ccn.ca/search/accredited-organizations"

PROVINCES = [
    "Ontario","Quebec","Québec","British Columbia","Alberta","Manitoba",
    "Saskatchewan","Nova Scotia","New Brunswick","Prince Edward Island",
    "Newfoundland","Yukon","Nunavut","Northwest Territories"
]

# ---------------------------
# Utilities
# ---------------------------
def log_step(msg: str) -> None:
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}")

def normalize_phone(raw: str, ext_hint: str = "") -> str:
    """
    Turn messy inputs (e.g., '+1-905-648-9611;ext=4121', '(403) 765 1209', '1 514 337 1000 x1082')
    into '(AAA) BBB-CCCC' optionally with ' xNNNN'.
    """
    raw = raw or ""
    # Extension from URI params like ';ext=1082' or '?ext=1082' or 'x1082'
    ext = ""
    m = re.search(r"(?:;|\?|&|[xX]|ext=)\s*([0-9]{2,7})", raw)
    if m:
        ext = m.group(1)
    if not ext and ext_hint:
        ext = ext_hint

    # Pull the main digits
    digits = re.findall(r"\d", raw)
    # Prefer last 10–11 digits (to skip country code noise)
    if len(digits) >= 11 and digits[0] == "1":
        digits = digits[-11:]  # keep 1 + 10
    if len(digits) >= 10:
        digits = digits[-10:]  # keep 10
        area, exch, last = "".join(digits[:3]), "".join(digits[3:6]), "".join(digits[6:10])
        phone = f"({area}) {exch}-{last}"
        if ext:
            phone += f" x{ext}"
        return phone

    # As a fallback, try to regex a phone-like thing from raw
    m = re.search(r"(?:\+?1[\s.-]?)?(?:\(?\d{3}\)?[\s.-]?)\d{3}[\s.-]?\d{4}", raw)
    if m:
        return normalize_phone(m.group(0), ext)

    return ""  # don’t return extensions-alone like '-9807'

def is_external_website(href: str) -> bool:
    """True if link is a non-SCC external website (exclude members-access, mailto/tel)."""
    if not href:
        return False
    href = href.strip()
    if href.startswith("mailto:") or href.startswith("tel:") or href.startswith("#") or href.lower().startswith("javascript:"):
        return False
    # Add scheme if missing so urlparse works
    if href.startswith("www."):
        href = "https://" + href
    try:
        u = urlparse(href)
    except Exception:
        return False
    host = (u.netloc or "").lower()
    path = (u.path or "").lower()
    if not host:
        return False
    if "scc-ccn.ca" in host:
        return False
    if "members-access" in path:
        return False
    return True

# ---------------------------
# Browser setup & nav
# ---------------------------
def setup_browser(headless: bool = False) -> webdriver.Chrome:
    log_step("Initializing Chrome WebDriver...")
    opts = Options()
    opts.add_argument("--start-maximized")
    opts.add_argument("--disable-gpu")
    opts.add_argument("--no-sandbox")
    if headless:
        opts.add_argument("--headless=new")
    driver = webdriver.Chrome(service=Service(ChromeDriverManager().install()), options=opts)
    driver.set_page_load_timeout(120)
    log_step("✅ Browser setup complete.")
    return driver

def load_page(driver: webdriver.Chrome, url: str) -> None:
    log_step(f"Loading page: {url}")
    driver.get(url)
    time.sleep(4)

def go_to_next_page(driver: webdriver.Chrome) -> bool:
    try:
        nxt = driver.find_element(By.CSS_SELECTOR, "a[rel='next'], li.pager__item--next a, .pager__next a")
        driver.execute_script("arguments[0].scrollIntoView(true);", nxt)
        time.sleep(0.6)
        nxt.click()
        log_step("➡️  Navigating to next page...")
        time.sleep(3.5)
        return True
    except Exception:
        log_step("✅ No more pages found.")
        return False

# ---------------------------
# Result list parsing
# ---------------------------
def parse_cards(driver: webdriver.Chrome) -> list[dict]:
    cards = driver.find_elements(
        By.CSS_SELECTOR,
        "[class*='search-result'] article, article.node--type-accredited-organization, .search-result"
    )
    if not cards:
        cards = driver.find_elements(By.CSS_SELECTOR, "article")

    rows = []
    for c in cards:
        try:
            a = c.find_element(By.CSS_SELECTOR, "h3 a, h2 a, .search-result__title a")
            name = a.text.strip()
            url = a.get_attribute("href") or ""
        except Exception:
            name, url = "", ""

        try:
            meta = c.find_element(
                By.CSS_SELECTOR,
                ".search-result__meta, .field--name-field-ao-category, .field--name-field-ao-type"
            ).text.strip()
        except Exception:
            meta = ""

        # location heuristic
        location = ""
        try:
            location = c.find_element(
                By.XPATH,
                ".//*[contains(text(),'Ontario') or contains(text(),'Quebec') or contains(text(),'Québec') "
                "or contains(text(),'British Columbia') or contains(text(),'Alberta') or contains(text(),'Manitoba') "
                "or contains(text(),'Saskatchewan') or contains(text(),'Nova Scotia') or contains(text(),'New Brunswick') "
                "or contains(text(),'Prince Edward Island') or contains(text(),'Newfoundland') or contains(text(),'Yukon') "
                "or contains(text(),'Nunavut') or contains(text(),'Northwest Territories')]"
            ).text.strip()
        except Exception:
            try:
                smalls = [e.text for e in c.find_elements(By.CSS_SELECTOR, "p, .field, .search-result__snippet")]
                location = next((s for s in smalls if any(p in s for p in PROVINCES)), "")
            except Exception:
                location = ""

        city, province = "", ""
        for prov in PROVINCES:
            if prov in location:
                province = prov
                parts = [p.strip("·, ") for p in location.split(prov)[0].split() if p.strip()]
                city = " ".join(parts[-2:]) if parts else ""
                break

        rows.append({
            "name": name,
            "city": city,
            "province": province,
            "category_or_program": meta,
            "detail_url": url
        })
    return rows

# ---------------------------
# Detail page parsing
# ---------------------------
def extract_contact_info(driver: webdriver.Chrome, detail_url: str) -> tuple[str, str, str, str]:
    """
    Extract contact person, email, phone, website.
    - Prefer elements within the main article content.
    - Phone comes from a real number (avoid extension-only).
    - Website excludes SCC self-links and members-access.
    """
    if not detail_url:
        return "", "", "", ""

    contact_person = email = phone = website = ""

    try:
        driver.get(detail_url)
        try:
            WebDriverWait(driver, 10).until(
                EC.presence_of_element_located(
                    (By.CSS_SELECTOR, "article.node--type-accredited-organization, main, .layout-content, .region-content")
                )
            )
        except Exception:
            time.sleep(2)

        # Root content (avoid header/footer)
        try:
            root = driver.find_element(By.CSS_SELECTOR, "article.node--type-accredited-organization")
        except Exception:
            root = driver.find_element(By.CSS_SELECTOR, "main, .layout-content, .region-content, article")

        # ----- EMAIL -----
        # ----- EMAIL -----
        email = ""
        # 1) mailto: link inside main content
        try:
            email_el = root.find_element(By.CSS_SELECTOR, "a[href^='mailto:']")
            href = email_el.get_attribute("href") or ""
            email = href.replace("mailto:", "").strip() or email_el.text.strip()
        except Exception:
            pass

        # 2) Label → next element (EN/FR), works when it's plain text or a non-mailto link
        if not email:
            def next_text_by_label_email(labels: list[str]) -> str:
                for lbl in labels:
                    xp = (
                        ".//*[normalize-space(translate(text(),"
                        "'ABCDEFGHIJKLMNOPQRSTUVWXYZÉÈÀÙÇÎÔÂÊËÏÜ','abcdefghijklmnopqrstuvwxyzéèàùçîôâêëïü'))="
                        f"'{lbl}']/following::*[1]"
                    )
                    try:
                        el = root.find_element(By.XPATH, xp)
                        t = (el.text or "").strip()
                        if not t:
                            t = (el.get_attribute("href") or "").strip()
                        if t:
                            return t
                    except Exception:
                        continue
                return ""

            candidate = next_text_by_label_email(["email:", "courriel:", "email", "courriel"])
            if candidate:
                # If it's an 'href' that starts with mailto:, strip it. Otherwise accept visible text.
                if candidate.lower().startswith("mailto:"):
                    email = candidate.split(":", 1)[1].strip()
                else:
                    email = candidate.strip()

        # 3) Regex fallback over visible text with de-obfuscation (e.g., name (at) domain (dot) com)
        if not email:
            text = root.text
            # normalize common obfuscations
            text = re.sub(r"\s*\[?\(?\s*at\s*\)?\]?\s*", "@", text, flags=re.I)
            text = re.sub(r"\s*\[?\(?\s*dot\s*\)?\]?\s*", ".", text, flags=re.I)
            m = re.search(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", text, re.I)
            if m:
                email = m.group(0)

        email = (email or "").strip()


        # ----- PHONE -----
        # Prefer tel: links in the content root
        tel_candidates = []
        try:
            for tel_el in root.find_elements(By.CSS_SELECTOR, "a[href^='tel:']"):
                href = tel_el.get_attribute("href") or ""
                txt = tel_el.text or ""
                tel_candidates.append((href, txt))
        except Exception:
            pass

        # Choose a candidate that yields a proper 10-digit number
        for href, txt in tel_candidates:
            # extension in URI form ;ext=####
            ext = ""
            m = re.search(r";ext=([0-9]{2,7})", href)
            if m:
                ext = m.group(1)
            candidate = normalize_phone(txt or href, ext_hint=ext)
            if candidate:
                phone = candidate
                break

        # If still empty, regex the visible text in root
        if not phone:
            root_text = root.text
            m = re.search(r"(?:\+?1[\s.-]?)?(?:\(?\d{3}\)?[\s.-]?)\d{3}[\s.-]?\d{4}(?:\s*(?:x|ext\.?|poste)\s*\d{2,7})?", root_text, re.I)
            if m:
                phone = normalize_phone(m.group(0))

        # ----- WEBSITE -----
        # Pick first external link in content root (not SCC, not members-access)
        try:
            for a in root.find_elements(By.CSS_SELECTOR, "a[href]"):
                href = (a.get_attribute("href") or a.text or "").strip()
                if not href:
                    continue
                # heuristic: sometimes text shows 'www.domain.com'
                text_candidate = a.text.strip()
                if is_external_website(href):
                    website = href
                    break
                if text_candidate.startswith("www.") and is_external_website(text_candidate):
                    website = "https://" + text_candidate
                    break
        except Exception:
            pass

        # ----- CONTACT PERSON -----
        # 1) Try label → next element pattern (EN/FR)
        def next_text_by_label(labels: list[str]) -> str:
            for lbl in labels:
                xp = (
                    ".//*[normalize-space(translate(text(),"
                    "'ABCDEFGHIJKLMNOPQRSTUVWXYZÉÈÀÙÇÎÔÂÊËÏÜ','abcdefghijklmnopqrstuvwxyzéèàùçîôâêëïü'))="
                    f"'{lbl}']/following::*[1]"
                )
                try:
                    el = root.find_element(By.XPATH, xp)
                    t = (el.text or "").strip()
                    if not t:
                        t = (el.get_attribute("href") or "").strip()
                    if t:
                        return t
                except Exception:
                    continue
            return ""

        # try with and without colon variants
        if not contact_person:
            contact_person = next_text_by_label([
                "contact person:", "personne-ressource:",
                "contact person", "personne-ressource"
            ]).strip()

        # 2) Fallback: loose text scan of the visible block (like the first working version)
        if not contact_person:
            try:
                body_text = root.text
                m = re.search(r"Contact\s*Person\s*[:\-]?\s*(.+)", body_text, re.I)
                if m:
                    contact_person = m.group(1).splitlines()[0].strip()
                else:
                    m = re.search(r"Personne-ressource\s*[:\-]?\s*(.+)", body_text, re.I)
                    if m:
                        contact_person = m.group(1).splitlines()[0].strip()
            except Exception:
                pass

        # final tidy
        contact_person = re.sub(r"\s+", " ", contact_person or "").strip()

        # Fallbacks
        if website and not website.lower().startswith(("http://", "https://")):
            website = "https://" + website

        contact_person = re.sub(r"\s+", " ", contact_person or "").strip()
        email = (email or "").strip()
        phone = (phone or "").strip()
        website = (website or "").strip()

        return contact_person, email, phone, website

    except Exception as e:
        log_step(f"⚠️  Contact extraction failed for {detail_url}: {e}")
        return "", "", "", ""


# ---------------------------
# Main
# ---------------------------
def main() -> None:
    log_step("----- SCRIPT STARTED -----")
    driver = setup_browser(headless=False)
    all_rows = []

    try:
        load_page(driver, START_URL)
        page = 1
        while True:
            log_step(f"Parsing page {page}...")
            all_rows.extend(parse_cards(driver))
            log_step(f"✅ Page {page} parsed — total so far: {len(all_rows)} records.")
            if not go_to_next_page(driver):
                break
            page += 1

        df = pd.DataFrame(all_rows).drop_duplicates(subset=["name", "detail_url"]).reset_index(drop=True)

        # Prepare contact columns
        for col in ["contact_person", "email", "phone", "website"]:
            df[col] = ""

        log_step("Extracting contact information from detail pages...")
        total = len(df)
        for i, row in df.iterrows():
            cp, em, ph, web = extract_contact_info(driver, row.get("detail_url", ""))
            if cp:  df.at[i, "contact_person"] = cp
            if em:  df.at[i, "email"] = em
            if ph:  df.at[i, "phone"] = ph
            if web: df.at[i, "website"] = web

            if (i + 1) % 10 == 0 or (i + 1) == total:
                log_step(f"Processed contact info for {i + 1} of {total} records...")

        out_path = os.path.join(os.getcwd(), "scc_accredited_orgs_full.csv")
        df.to_csv(out_path, index=False, encoding="utf-8-sig")
        log_step("✅ Completed scraping all pages and contact details.")
        log_step(f"📁 File saved to:\n    {out_path}")
        log_step(f"Total records written: {len(df)}")

    except Exception as e:
        log_step(f"❌ Error encountered: {e}")
    finally:
        driver.quit()
        log_step("Browser closed.")
        log_step("----- SCRIPT COMPLETED -----")

if __name__ == "__main__":
    main()

import httpx
from datetime import datetime, date, timedelta
import pandas as pd
from bs4 import BeautifulSoup
from typing import List, Dict
import re
from tenacity import retry, stop_after_attempt, wait_fixed, retry_if_exception_type, RetryError
import logging

logging.basicConfig(level=logging.INFO)

class PpiCrawler:
    def __init__(self, start_date: datetime.date):
        self.name = "ppi_crawler"
        self.allowed_domains = ["abicom.com.br"]
        self.base_url = "https://abicom.com.br"
        self.today = datetime.today().date()
        self.start_date = start_date
        logging.info(f"Initialized PpiCrawler with start_date={self.start_date} and today={self.today}")

    @retry(stop=stop_after_attempt(5), wait=wait_fixed(5), retry=retry_if_exception_type(httpx.HTTPError))
    def _safe_request(self, client: httpx.Client, url: str):
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.5",
            "Referer": "https://www.google.com/"
        }
        try:
            logging.info(f"Sending GET request to {url}")
            response = client.get(url, headers=headers, timeout=10, follow_redirects=True)
            response.raise_for_status()
            return response
        except Exception as e:
            logging.info(f"Request failed for {url}: {e}")
            return None

    def check_date(self, client: httpx.Client) -> bool:
        response = self._safe_request(client, f"{self.base_url}/categoria/ppi/")
        if response is None:
            return False

        soup = BeautifulSoup(response.text, 'html.parser')
        
        # Parse the response to get the last date from the page content
        last_date_text = soup.find('h5', class_="card-title").get_text(strip=True).split(' - ')[-1]
        try:
            logging.info(f"Checking if latest date on ABICOM ({last_date_text}) matches today ({self.today})")
            last_date = pd.to_datetime(last_date_text, dayfirst=True).date()
            return last_date == self.today
        except ValueError:
            logging.info(f"Failed to parse date {last_date_text}")
            return False
    
    def _process_content(self, content_raw: List[str]) -> Dict[str, float]:
        full_text = ' '.join(content_raw)
        
        diesel_pct = None
        gasolina_pct = None
        
        # 1. Extração de Porcentagens
        # Tentar layout novo: "Óleo Diesel: -15%" e "Gasolina: +4%"
        diesel_match = re.search(r'Óleo Diesel:.*?([-+]?\d+)\%', full_text, re.IGNORECASE | re.DOTALL)
        gasolina_match = re.search(r'Gasolina:.*?([-+]?\d+)\%', full_text, re.IGNORECASE | re.DOTALL)
        
        if diesel_match and gasolina_match:
            diesel_pct = float(diesel_match.group(1))
            gasolina_pct = float(gasolina_match.group(1))
        else:
            # Fallback layout antigo: "Defasagem média de -X%"
            old_matches = re.findall(r'Defasagem média de.*?([-+]?\d+)\%', full_text, re.IGNORECASE | re.DOTALL)
            if old_matches and len(old_matches) >= 2:
                diesel_pct = float(old_matches[0])
                gasolina_pct = float(old_matches[-1])

        # 2. Extração de Valores em Reais (BRL)
        diesel_brl = None
        gasolina_brl = None
        
        # Match 'média de R$ -1,90', 'Média: -R$ 1,90' ou 'Média: R$ -1,90'
        brl_pattern = re.compile(r'(?:média(?: de)?|Média)\s*[:]?\s*([+-–]?\s*R\$\s*[+-–]?\s*[0-9,]+)', re.IGNORECASE | re.DOTALL)
        brl_matches = brl_pattern.findall(full_text)
        
        if len(brl_matches) >= 2:
            def parse_brl(s):
                s = s.replace('R$', '').replace(' ', '').replace('–', '-').replace(',', '.')
                return float(s)
            
            diesel_brl = parse_brl(brl_matches[0])
            gasolina_brl = parse_brl(brl_matches[1])
        else:
            logging.warning("No BRL strict pattern found in the parsed text.")

        return {
            'diesel_pct': diesel_pct,
            'diesel_brl': diesel_brl,
            'gasolina_pct': gasolina_pct,
            'gasolina_brl': gasolina_brl
        }

    def fetch_content(self, client: httpx.Client, date: str) -> Dict[str, float]:
        url = f"{self.base_url}/ppi/ppi-{date}/"
        logging.info(f"Fetching content for date: {date}")
        response = self._safe_request(client, url)
        date_norm = pd.to_datetime(date, dayfirst=True).date().strftime('%Y-%m-%d')
        if response is None:
            logging.warning(f"Failed to fetch content for {date_norm}, returning nulls")
            return {'date': date_norm, 'diesel_pct': None, 'diesel_brl': None, 'gasolina_pct': None, 'gasolina_brl': None}

        soup = BeautifulSoup(response.text, 'html.parser')
    
        # Procurar o main post content clássico
        content_div = soup.select_one('.elementor-widget-theme-post-content')
        
        if content_div is None:
            logging.warning(f"Could not find old layout in HTML for {date_norm}. Trying new layout...")
            widgets = soup.select('.elementor-widget-text-editor')
            
            if not widgets:
                logging.error(f"Could not find any known content layout in HTML for {date_norm}")
                return {'date': date_norm, 'diesel_pct': None, 'diesel_brl': None, 'gasolina_pct': None, 'gasolina_brl': None}
            
            content_raw = [w.get_text(separator=' ', strip=True) for w in widgets]
        else:
            content_raw = [content_div.get_text(separator=' ', strip=True)]

        try:
            processed_content = self._process_content(content_raw)
            logging.info(f"Successfully processed content for {date_norm}: {processed_content}")
            
            # Unnest content keys and combine with date
            return {**{'date': date_norm}, **processed_content}
        except Exception as e:
            logging.error(f"Failed to process raw text content for {date_norm}: {e}")
            return {'date': date_norm, 'diesel_pct': None, 'diesel_brl': None, 'gasolina_pct': None, 'gasolina_brl': None}

    def run(self):
        with httpx.Client() as client:
            if self.check_date(client):
                logging.info("Latest date matches today's date, continuing the script.")

                date_range_raw = pd.date_range(start=self.start_date, end=self.today, freq='B')
                date_range = [date.strftime('%d-%m-%Y') for date in date_range_raw]
                logging.info(f"Will attempt to fetch data for dates: {date_range}")

                results = []
                for date in date_range:
                    try:
                        result = self.fetch_content(client, date)
                        results.append(result)
                    except Exception as e:
                        logging.error(f"Error processing data for date {date}: {e}", exc_info=True)

                return results  # Return collected results

            else:
                logging.info("Latest date does not match today's date, stopping the crawler.")
                return None  # Return an empty list if the crawl was stopped

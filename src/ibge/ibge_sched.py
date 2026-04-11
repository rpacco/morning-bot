import httpx
import pandas as pd
from datetime import datetime
from bs4 import BeautifulSoup
import logging

def fetch_calendar_data(url: str, logger: logging.Logger = None) -> str:
    if logger:
        logger.info(f"Fetching IBGE calendar data from {url}")
        
    with httpx.Client(follow_redirects=True) as client:
        response = client.get(url)
        response.raise_for_status()  # Ensure we got a successful response
        
        if logger:
            logger.info("Successfully fetched calendar HTML data.")
            
        return response.text

def parse_calendar_html(html: str, logger: logging.Logger = None) -> pd.DataFrame:
    if logger:
        logger.info("Initializing HTML parsing using BeautifulSoup.")
        
    soup = BeautifulSoup(html, 'html.parser')
    calendar = soup.select("ul.agenda--lista")
    
    if not calendar:
        if logger:
            logger.info("No calendar container found in the HTML.")
        return pd.DataFrame()
        
    title_elements = soup.select("ul.agenda--lista div.agenda--lista__evento")
    divulga_data = soup.select("ul.agenda--lista div.agenda--lista__data")
    ref_data = soup.select("ul.agenda--lista p.metadados.metadados--agenda")
    
    data = []
    for title, data_value, ref_value in zip(title_elements, divulga_data, ref_data):
        data.append({
            'title': title.get_text(strip=True),
            'divulgacao': pd.to_datetime(
                data_value.get_text(strip=True),
                dayfirst=True
            ),
            'referencia': ref_value.get_text(strip=True)
        })

    if logger:
        logger.info(f"Parsed {len(data)} initial events from HTML list.")

    df = pd.DataFrame(data)
    
    if df.empty:
        if logger:
            logger.info("Parsed data structure is empty.")
        return df
        
    df['title'] = df['title'].str.replace('Período de referência.*', '', regex=True)
    df['referencia'] = df['referencia'].str.extract(r': (\d{1,2}/\d{4})')
    df['referencia'] = pd.to_datetime(df['referencia'], format='%m/%Y')

    if logger:
        logger.info("Loading reference mapping file: src/ibge/cat_ibge.csv")
        
    with open('src/ibge/cat_ibge.csv', 'r') as f:
        cat_ibge_df = pd.read_csv(f, delimiter=',', dtype=str)

    df = pd.merge(df, cat_ibge_df, left_on='title', right_on='indicator', how='left')
    df['divulgacao'] = pd.to_datetime(df['divulgacao'])
    df.set_index('divulgacao', drop=True, inplace=True)
    df = df.drop('indicator', axis=1)
    df = df.dropna().sort_index(ascending=True)

    today = datetime.today().date()
    
    if logger:
        logger.info(f"Filtering the dataset for today's date: {today}")

    try:
        df = df.loc[f'{today}']
        if logger:
            logger.info("Successfully filtered metrics for today.")
        return df
    except KeyError:
        if logger:
            logger.info(f"No indicators matched the date {today} in the filtered dataframe.")
        return pd.DataFrame()  # Empty DataFrame if no data for today

def run_crawler(logger: logging.Logger = None, **kwargs) -> pd.DataFrame:
    if logger:
        logger.info("Starting IBGE Crawler execution.")
        
    url = "https://www.ibge.gov.br/calendario/mensal.html"
    
    try:
        html = fetch_calendar_data(url, logger)
        df = parse_calendar_html(html, logger)
        
        if isinstance(df, pd.DataFrame) and not df.empty:
            if logger:
                logger.info(f"{len(df)} indicators release predicted for today")
            return df
        elif isinstance(df, pd.Series) and not df.empty:
            if logger:
                logger.info(f"{len(df)} indicators release predicted for today")
            return df.to_frame().T
        else:
            if logger:
                logger.warning("No data returned from IBGE scheduler")
            return None
    except Exception as e:
        if logger:
            logger.error(f"Error during IBGE crawler execution: {e}")
        return None

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
    _logger = logging.getLogger("ibge_sched_test")
    df_sched = run_crawler(logger=_logger)
    print("\n=== IBGE Sched Test ===")
    print(df_sched)
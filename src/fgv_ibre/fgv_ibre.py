from .client_login import FGVPortalClient
import httpx
import pandas as pd
from bs4 import BeautifulSoup
import logging

# Configure basic logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
import io

class FGVSpider:
    def __init__(self, client=None, serie=None, columns=None, logger=None, ref_date=None):
        """
        Modificação do construtor para aceitar o client já autenticado como parâmetro.
        """
        self.client = client  # Agora recebemos o client já autenticado
        self.base_url = "https://extra-ibre.fgv.br/IBRE/sitefgvdados/default.aspx"
        self.serie = serie
        self.result_df = pd.DataFrame()
        self.columns = columns
        self.ref_date = ref_date
        if logger is None:
            # Set up Google Cloud Logger
            self.logger = logging.getLogger('fgv_spider')
        else:
            self.logger = logger
        self.logger.info(f"Spider initialized with serie: {self.serie} and columns: {self.columns}")

    def _get_initial_page(self):
        try:
            self.logger.debug("Getting initial page")
            # Aqui estamos fazendo o "refresh" da página utilizando a URL já logada
            response = self.client.get(self.base_url)  # Usando a base_url que foi configurada
            self.logger.debug(f"Initial page response status code: {response.status_code}")
            return response
        except Exception as e:
            self.logger.error(f"Failed to get initial page: {str(e)}")
            return None

    def _parse_initial_page(self, response):
        try:
            self.logger.debug("Parsing initial page")
            soup = BeautifulSoup(response.text, 'html.parser')
            form_data = self._get_initial_form_data(soup)
            form_data["ctl00$txtBuscarSeries"] = ','.join(self.serie)
            for i in range(len(self.serie)):
                form_data[f"ctl00$cphConsulta$dlsSerie$ctl0{i}$chkSerieEscolhida"] = "on"
            self.logger.debug("Posting form data to initial page")
            return self._post_form(response.url, form_data)
        except Exception as e:
            self.logger.error(f"Failed to parse initial page: {str(e)}")
            return None

    def _parse_step2_page(self, response):
        try:
            self.logger.debug("Parsing step 2 page")
            soup = BeautifulSoup(response.text, 'html.parser')
            form_data = self._get_step2_form_data(soup)
            form_data["ctl00$txtBuscarSeries"] = ','.join(self.serie)
            for i in range(len(self.serie)):
                form_data[f"ctl00$cphConsulta$dlsSerie$ctl0{i}$chkSerieEscolhida"] = "on"
                form_data[f"ctl00$dlsSerie$ctl0{i}$chkSerieEscolhida"] = "on"
            self.logger.debug("Posting form data to step 2 page")
            return self._post_form(response.url, form_data)
        except Exception as e:
            self.logger.error(f"Failed to parse step 2 page: {str(e)}")
            return None

    def _parse_step3_page(self, response):
        try:
            self.logger.debug("Parsing step 3 page")
            soup = BeautifulSoup(response.text, 'html.parser')
            form_data = self._get_step3_form_data(soup)
            form_data["ctl00$txtBuscarSeries"] = ','.join(self.serie)
            for i in range(len(self.serie)):
                form_data[f"ctl00$dlsSerie$ctl0{i}$chkSerieEscolhida"] = "on"
                form_data[f"ctl00$cphConsulta$dlsSerie$ctl0{i}$chkSerieEscolhida"] = "on"
            form_data["ctl00$cphConsulta$butVisualizarResultado"] = "Visualizar e salvar"
            form_data["ctl00$txtBuscarSeries"] = ""
            self.logger.debug("Posting form data to step 3 page")
            return self._post_form(response.url, form_data)
        except Exception as e:
            self.logger.error(f"Failed to parse step 3 page: {str(e)}")
            return None

    def _parse_results(self, response):
        try:
            self.logger.debug("Parsing results page")
            soup = BeautifulSoup(response.text, 'html.parser')
            iframe = soup.find('iframe', id='cphConsulta_ifrVisualizaConsulta')
            if iframe:
                iframe_src = iframe.get('src')
                self.logger.debug("Getting iframe content")
                return self.client.get(f"https://extra-ibre.fgv.br{iframe_src}")
        except Exception as e:
            self.logger.error(f"Failed to parse results page: {str(e)}")
            return None

    def _parse_iframe_content(self, response):
        try:
            self.logger.debug("Parsing iframe content")
            soup = BeautifulSoup(response.text, 'html.parser')
            table = soup.find('table', id='xgdvConsulta_DXMainTable')
            if table:
                tables = pd.read_html(io.StringIO(str(table)), header=0)
                df = tables[0]
                df = self._clean_df(df)
                self.logger.debug(f"DataFrame created with {len(df)} rows.")
                return df
        except Exception as e:
            self.logger.error(f"Failed to parse iframe content: {str(e)}")

    def _clean_df(self, df):
        try:
            self.logger.debug("Cleaning DataFrame")
            date_format = len(df['Data'].str.split('/', expand=True).columns)
            df['Data'] = pd.to_datetime(
                df['Data'], 
                format='%m/%Y' if date_format == 2 else '%d/%m/%Y', 
                errors='coerce'
            )
            df.set_index('Data', drop=True, inplace=True)
            df.columns = self.columns
            for col in df.columns:
                df[col] = pd.to_numeric(df[col], errors='coerce')
            df_date = df.index[-1].date()
            self.logger.debug(f"Checking data update: DataFrame last date {df_date}, reference date {self.ref_date}")
            if df_date == self.ref_date:
                return df
            else:
                self.logger.warning(f"Data not updated on source yet")
                return None
        except Exception as e:
            self.logger.error(f"Failed to clean DataFrame: {str(e)}")
            return None

    def _get_initial_form_data(self, soup):
        try:
            self.logger.debug("Getting initial form data")
            return {
                "__VIEWSTATE": soup.find('input', id="__VIEWSTATE")['value'],
                "__VIEWSTATEGENERATOR": soup.find('input', id="__VIEWSTATEGENERATOR")['value'],
                "__VIEWSTATEENCRYPTED": '',
                "ctl00$smg": "ctl00$updpgeral|ctl00$butBuscarSeries",
                "ctl00$drpFiltro": "C",
                "ctl00$cphConsulta$rblConsultaHierarquia": "COMPARATIVA",
                "ctl00$cphConsulta$cpeLegenda_ClientState": "false",
                "ctl00$cphConsulta$chkEscolhida": "on",
                "ctl00$cphConsulta$gnResultado": "rbtSerieHistorica",
                "ctl00$cphConsulta$txtMes": "__/__/____",
                "ctl00$cphConsulta$mkeMes_ClientState": "",
                "ctl00$cphConsulta$txtPeriodoInicio": "__/__/____",
                "ctl00$cphConsulta$mkePeriodoInicio_ClientState": "",
                "ctl00$cphConsulta$txtPeriodoFim": "__/__/____",
                "ctl00$cphConsulta$mkePeriodoFim_ClientState": "",
                "ctl00$cphConsulta$chkFormatoAmericano": "on",
                "ctl00$txtBAPalavraChave": "",
                "ctl00$rblTipoTexto": "E",
                "ctl00$txtBAColuna": "",
                "ctl00$txtBAIncluida": "",
                "ctl00$txtBAAtualizada": "",
                "ctl00$butBuscarSeries": "OK"
            }
        except Exception as e:
            self.logger.error(f"Failed to get initial form data: {str(e)}")
            return None

    def _get_step2_form_data(self, soup):
        try:
            self.logger.debug("Getting step 2 form data")
            return {
                "__VIEWSTATE": soup.find('input', id="__VIEWSTATE")['value'],
                "__VIEWSTATEGENERATOR": soup.find('input', id="__VIEWSTATEGENERATOR")['value'],
                "__VIEWSTATEENCRYPTED": '',
                "ctl00$smg": "ctl00$updpBuscarSeries|ctl00$butBuscarSeriesOK",
                "ctl00$drpFiltro": "C",
                "ctl00$cphConsulta$rblConsultaHierarquia": "COMPARATIVA",
                "ctl00$cphConsulta$cpeLegenda_ClientState": "false",
                "ctl00$cphConsulta$chkEscolhida": "on",
                "ctl00$cphConsulta$gnResultado": "rbtSerieHistorica",
                "ctl00$cphConsulta$txtMes": "__/__/____",
                "ctl00$cphConsulta$mkeMes_ClientState": "",
                "ctl00$cphConsulta$txtPeriodoInicio": "__/__/____",
                "ctl00$cphConsulta$mkePeriodoInicio_ClientState": "",
                "ctl00$cphConsulta$txtPeriodoFim": "__/__/____",
                "ctl00$cphConsulta$mkePeriodoFim_ClientState": "",
                "ctl00$cphConsulta$chkFormatoAmericano": "on",
                "ctl00$txtBAPalavraChave": "",
                "ctl00$rblTipoTexto": "E",
                "ctl00$txtBAColuna": "",
                "ctl00$txtBAIncluida": "",
                "ctl00$txtBAAtualizada": "",
                "ctl00$butBuscarSeriesOK": "OK"
            }
        except Exception as e:
            self.logger.error(f"Failed to get step 2 form data: {str(e)}")
            return None

    def _get_step3_form_data(self, soup):
        try:
            self.logger.debug("Getting step 3 form data")
            return {
                "__VIEWSTATE": soup.find('input', id="__VIEWSTATE")['value'],
                "__VIEWSTATEGENERATOR": soup.find('input', id="__VIEWSTATEGENERATOR")['value'],
                "__VIEWSTATEENCRYPTED": '',
                "ctl00$smg": "ctl00$updpAreaConsulta|ctl00$cphConsulta$butVisualizarResultado",
                "ctl00$drpFiltro": "E",
                "ctl00$cphConsulta$rblConsultaHierarquia": "COMPARATIVA",
                "ctl00$cphConsulta$cpeLegenda_ClientState": "false",
                "ctl00$cphConsulta$chkEscolhida": "on",
                "ctl00$cphConsulta$gnResultado": "rbtSerieHistorica",
                "ctl00$cphConsulta$txtMes": "__/__/____",
                "ctl00$cphConsulta$mkeMes_ClientState": "",
                "ctl00$cphConsulta$txtPeriodoInicio": "__/__/____",
                "ctl00$cphConsulta$mkePeriodoInicio_ClientState": "",
                "ctl00$cphConsulta$txtPeriodoFim": "__/__/____",
                "ctl00$cphConsulta$mkePeriodoFim_ClientState": "",
                "ctl00$cphConsulta$chkFormatoAmericano": "on",
                "ctl00$txtBAPalavraChave": "",
                "ctl00$rblTipoTexto": "E",
                "ctl00$txtBAColuna": "",
                "ctl00$txtBAIncluida": "",
                "ctl00$txtBAAtualizada": ""
            }
        except Exception as e:
            self.logger.error(f"Failed to get step 3 form data: {str(e)}")
            return None

    def _post_form(self, url, form_data):
        try:
            self.logger.debug("Posting form data")
            response = self.client.post(url, data=form_data)
            self.logger.debug(f"Form post response status code: {response.status_code}")
            return response
        except Exception as e:
            self.logger.error(f"Failed to post form data: {str(e)}")
            return None

    def run(self):
        self.logger.info("Running spider")

        response = self._get_initial_page()
        if response is None:
            self.logger.error("Failed to get initial page")
            return

        response = self._parse_initial_page(response)
        if response is None:
            self.logger.error("Failed to parse initial page")
            return

        response = self._parse_step2_page(response)
        if response is None:
            self.logger.error("Failed to parse step 2 page")
            return

        response = self._parse_step3_page(response)
        if response is None:
            self.logger.error("Failed to parse step 3 page")
            return

        response = self._parse_results(response)
        if response is None:
            self.logger.error("Failed to parse results page")
            return

        result_df = self._parse_iframe_content(response)
        if result_df is not None:
            self.result_df = result_df
            self.logger.info("Spider run completed successfully")
        else:
            self.logger.warning("Spider run did not produce results")
        
        return self.result_df
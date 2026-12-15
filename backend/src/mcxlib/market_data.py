import pandas as pd
import requests
from mcxlib.libutil import *
import json
import calendar
import logging

logger = logging.getLogger(__name__)

# Default timeout for all MCX API requests (v9.3)
MCX_API_TIMEOUT = 15


def get_recent_expires(commodity:str = 'ALL') -> pd.DataFrame:
    """
    get recent expiry for commodity
    :param commodity: any of the list ['ALL', 'CRUDEOIL', 'COPPER', 'GOLD', 'GOLDM', 'NATURALGAS', 'SILVER', 'SILVERM', 'ZINC']
    :return: panda dataframe
    """
    url = "https://www.mcxindia.com/backpage.aspx/GetExpirywisePutCallRatio"
    payload = {}
    headers = get_headers(use_for='put-call-ratio')
    try:
        data_dict = requests.post(url, headers=headers, data=payload, timeout=MCX_API_TIMEOUT).json()
        data_df = pd.DataFrame.from_dict(data_dict['d']['Data'])
        drop_cols = [col for col in ['ExtensionData', 'Date', 'Ratio'] if col in data_df.columns]
        if drop_cols:
            data_df.drop(columns=drop_cols, inplace=True)
    except requests.exceptions.Timeout:
        logger.warning(f"MCX API timeout for get_recent_expires")
        raise ValueError(f"MCX API timeout - request took longer than {MCX_API_TIMEOUT}s")
    except Exception as e:
        raise ValueError(f" data not found / Invalid request  : MCX error:{e}")
    
    if data_df.empty:
        raise ValueError(f"No expiry data returned from MCX API for {commodity}")
    
    if not commodity == 'ALL':
        # Check if Symbol column exists, if not try common alternatives
        symbol_col = None
        for col in ['Symbol', 'symbol', 'Commodity', 'commodity', 'SYMBOL']:
            if col in data_df.columns:
                symbol_col = col
                break
        
        if symbol_col:
            filtered_df = data_df[data_df[symbol_col].str.upper() == commodity.upper()]
            if not filtered_df.empty:
                data_df = filtered_df
            else:
                # Commodity not found - log available symbols and raise error
                available = data_df[symbol_col].unique().tolist() if symbol_col else []
                logger.warning(f"Commodity '{commodity}' not found. Available: {available}")
                raise ValueError(f"Commodity '{commodity}' not found. Available commodities: {available}")
        else:
            # No symbol column - log available columns for debugging
            logger.warning(f"No Symbol column found in MCX API response. Available columns: {data_df.columns.tolist()}")
            # Return all data and let caller handle it
    
    if data_df.empty:
        raise ValueError(f"No data found for commodity: {commodity}")
    return data_df

def get_market_watch() -> pd.DataFrame:
    """
    get live market watch on MCX
    :return: panda dataframe
    """
    url="https://www.mcxindia.com/backpage.aspx/GetMarketWatch"
    payload = {}
    headers = get_headers(use_for='market-watch')
    try:
        data_dict = requests.request("POST", url, headers=headers, data=payload, timeout=MCX_API_TIMEOUT).json()
        data_df = pd.DataFrame.from_dict(data_dict['d']['Data'])
        drop_cols = [c for c in ['__type', 'LTT'] if c in data_df.columns]
        if drop_cols:
            data_df.drop(columns=drop_cols, inplace=True)
    except requests.exceptions.Timeout:
        logger.warning(f"MCX API timeout for get_market_watch")
        raise ValueError(f"MCX API timeout - request took longer than {MCX_API_TIMEOUT}s")
    except Exception as e:
        raise ValueError(f" No Data Found : MCX error:{e}")
    return data_df


def get_heat_map() -> pd.DataFrame:
    """
    get live market heat map on MCX
    :return: panda dataframe
    """
    url="https://www.mcxindia.com/backpage.aspx/GetHeatMap"
    payload = {}
    headers = get_headers(use_for='heatmap')
    try:
        data_dict = requests.post(url, headers=headers, data=payload, timeout=MCX_API_TIMEOUT).json()
        data_df = pd.DataFrame.from_dict(data_dict['d']['Data'])
        data_df.drop(columns=['__type', 'Dttm'], inplace=True)
    except requests.exceptions.Timeout:
        logger.warning(f"MCX API timeout for get_heat_map")
        raise ValueError(f"MCX API timeout - request took longer than {MCX_API_TIMEOUT}s")
    except Exception as e:
        raise ValueError(f" No heatmap Data Found : MCX error:{e}")
    return data_df


def get_top_gainers() -> pd.DataFrame:
    """
    get live market top gainers on MCX
    :return: panda dataframe
    """
    url = "https://www.mcxindia.com/backpage.aspx/GetGainer"
    payload = {}
    headers = get_headers(use_for='top-gainers')
    try:
        data_dict = requests.post(url, headers=headers, data=payload, timeout=MCX_API_TIMEOUT).json()
        data_df = pd.DataFrame.from_dict(data_dict['d']['Data'])
        data_df.drop(columns=['ExtensionData', 'LTT'], inplace=True)
    except requests.exceptions.Timeout:
        logger.warning(f"MCX API timeout for get_top_gainers")
        raise ValueError(f"MCX API timeout - request took longer than {MCX_API_TIMEOUT}s")
    except Exception as e:
        raise ValueError(f" No top-gainers Data Found / Invalid request  : MCX error:{e}")
    return data_df


def get_top_losers() -> pd.DataFrame:
    """
    get live market top losers on MCX
    :return: panda dataframe
    """
    url = "https://www.mcxindia.com/backpage.aspx/GetLosers"
    payload = {}
    headers = get_headers(use_for='top-losers')
    try:
        data_dict = requests.post(url, headers=headers, data=payload, timeout=MCX_API_TIMEOUT).json()
        data_df = pd.DataFrame.from_dict(data_dict['d']['Data'])
        data_df.drop(columns=['ExtensionData', 'LTT'], inplace=True)
    except requests.exceptions.Timeout:
        logger.warning(f"MCX API timeout for get_top_losers")
        raise ValueError(f"MCX API timeout - request took longer than {MCX_API_TIMEOUT}s")
    except Exception as e:
        raise ValueError(f" No top-losers Data Found / Invalid request  : MCX error:{e}")
    return data_df


def get_most_active_contracts(instrument:str = 'ALL') -> pd.DataFrame:
    """
    get live market most active contract on MCX
    :param instrument: any value from the list ['ALL','FUTCOM','FUTIDX','OPTCOM','OPTFUT']
    :return: panda dataframe
    """
    headers = get_headers(use_for='most-active-contracts')
    url = "https://www.mcxindia.com/backpage.aspx/GetMostActiveContractByVolumeFilter"
    payload = json.dumps({
                            "InstrumentType": f'{instrument}'
                        })
    try:
        data_dict = requests.request("POST", url, headers=headers, data=payload, timeout=MCX_API_TIMEOUT).json()
        data_df = pd.DataFrame.from_dict(data_dict['d']['Data'])
        data_df.drop(columns=['ExtensionData', 'Date', 'Unit'], inplace=True)
    except requests.exceptions.Timeout:
        logger.warning(f"MCX API timeout for get_most_active_contracts")
        raise ValueError(f"MCX API timeout - request took longer than {MCX_API_TIMEOUT}s")
    except Exception as e:
        raise ValueError(f" No most-active-contracts Data Found / Invalid request : MCX error:{e}")
    return data_df


def get_most_active_puts_calls(option_type:str = 'PE',
                               product:str = 'ALL',
                               instrument:str = 'OPTFUT') -> pd.DataFrame:
    """
    get live market most active put/calls on MCX
    :param option_type: any value from the list ['PE','CE']
    :param product: any value from the list ['ALL','COPPER','CRUDEOIL','GOLD','GOLDM','NATURALGAS',
                                            'SILVER','SILVERM','ZINC']
    :param instrument: any value from the list ['OPTCOM','OPTIONS']
    :return: panda dataframe
    """
    headers = get_headers(use_for='most-active-puts-calls')
    url = "https://www.mcxindia.com/backpage.aspx/GetMostActiveOptionsContractsByVolume"
    payload_param = {'OptionType':f'{option_type}','Product':f'{product}','InstrumentType':f'{instrument}'}
    payload = f"{payload_param}"
    try:
        data_dict = requests.request("POST", url, headers=headers, data=payload, timeout=MCX_API_TIMEOUT).json()
        data_df = pd.DataFrame.from_dict(data_dict['d']['Data'])
        data_df.drop(columns=['ExtensionData', 'LTT'], inplace=True)
    except requests.exceptions.Timeout:
        logger.warning(f"MCX API timeout for get_most_active_puts_calls")
        raise ValueError(f"MCX API timeout - request took longer than {MCX_API_TIMEOUT}s")
    except Exception as e:
        raise ValueError(f" No Data Found / Invalid request : MCX error:{e}")
    return data_df


def get_bhav_copy(trade_date:str = '20230102',
                  instrument:str = 'ALL') -> pd.DataFrame:
    """
    get bhav copy
    :param trade_date: in str format : YYYYMMDD
    :param instrument: any value from the list ['ALL','FUTCOM','FUTIDX','OPTCOM','OPTFUT']
    :return: panda dataframe
    """
    headers = get_headers(use_for='bhavcopy')
    url="https://www.mcxindia.com/backpage.aspx/GetDateWiseBhavCopy"
    payload_param = {'Date': f'{trade_date}', 'InstrumentName': f'{instrument}'}
    payload = f"{payload_param}"
    try:
        data_dict = requests.request("POST", url, headers=headers, data=payload, timeout=MCX_API_TIMEOUT).json()
        data_df = pd.DataFrame.from_dict(data_dict['d']['Data'])
        data_df.drop(columns='__type', inplace=True)
    except requests.exceptions.Timeout:
        logger.warning(f"MCX API timeout for get_bhav_copy")
        raise ValueError(f"MCX API timeout - request took longer than {MCX_API_TIMEOUT}s")
    except Exception as e:
        raise ValueError(f" No Data Found / Invalid parameters : MCX error:{e}")
    return data_df


def get_historical_date_wise_data(start_date:str = '20230101',
                                  end_date:str = '20231103',) -> pd.DataFrame:
    """
    to get date wise history data in a panda dataframe
    Date range cannot be greater than 365 days
    :param start_date: in str format : YYYYMMDD
    :param end_date: in str format : YYYYMMDD
    :return: panda dataframe
    """
    headers = get_headers(use_for='historical-data')
    url = "https://www.mcxindia.com/backpage.aspx/GetHistoricalDataDetails"
    payload = json.dumps({
                            "GroupBy": "D",
                            "Segment": "ALL",
                            "CommodityHead": "ALL",
                            "Commodity": "ALL",
                            "Startdate": f"{start_date}",
                            "EndDate": f"{end_date}",
                            "InstrumentName": "ALL"
                        })
    validate_date_param(start_date=start_date, end_date=end_date)
    try:
        data_dict = requests.request("POST", url, headers=headers, data=payload, timeout=MCX_API_TIMEOUT).json()
        data_df = pd.DataFrame.from_dict(data_dict['d']['Data'])
        data_df['Date'] = pd.to_datetime(data_df['Date'])
        data_df.drop(columns=['__type', 'Year', 'Month'], inplace=True)
    except requests.exceptions.Timeout:
        logger.warning(f"MCX API timeout for get_historical_date_wise_data")
        raise ValueError(f"MCX API timeout - request took longer than {MCX_API_TIMEOUT}s")
    except Exception as e:
        raise ValueError(f" No Data Found / Invalid parameters : MCX error:{e}")
    return data_df


def get_mcx_icomdex_indices() -> pd.DataFrame:
    """
    get MCX iCOMDEX Indices
    :return: panda dataframe
    """
    url = "https://www.mcxindia.com/backpage.aspx/GetMCXIComdexIndicesDetails"
    payload = json.dumps({
        "Instrument_Identifier": "0",
        "Lang": "en"
    })
    headers = get_headers(use_for='mcx-icomdex-indices')
    try:
        data_dict = requests.post(url, headers=headers, data=payload, timeout=MCX_API_TIMEOUT).json()
        data_df = pd.DataFrame.from_dict(data_dict['d']['Data'])
        data_df.drop(columns=['__type'], inplace=True)
    except requests.exceptions.Timeout:
        logger.warning(f"MCX API timeout for get_mcx_icomdex_indices")
        raise ValueError(f"MCX API timeout - request took longer than {MCX_API_TIMEOUT}s")
    except Exception as e:
        raise ValueError(f" No Data Found / Invalid request  : MCX error:{e}")
    return data_df


def get_pro_cli_details(trade_month:str = '202301') -> pd.DataFrame:
    """
    get PRO CLI Details for given month
    :param trade_month: in str format : YYYYMM
    :return: panda dataframe
    """
    headers = get_headers(use_for='pro-cli-details')
    url = "https://www.mcxindia.com/backpage.aspx/GetPROClientDetailsSegmentWise"
    payload = json.dumps({
        "GroupBy": "M",
        "Segment": "ALL",
        "CommodityHead": "ALL",
        "Commodity": "ALL",
        "Startdate": f"{trade_month}"
    })
    try:
        data_dict = requests.request("POST", url, headers=headers, data=payload, timeout=MCX_API_TIMEOUT).json()
        data_df = pd.DataFrame.from_dict(data_dict['d']['Data'])
        data_df['Date'] = pd.to_datetime(data_df['Date'])
        data_df.drop(columns=['ExtensionData', 'TradingDate', 'Date'], inplace=True)
    except requests.exceptions.Timeout:
        logger.warning(f"MCX API timeout for get_pro_cli_details")
        raise ValueError(f"MCX API timeout - request took longer than {MCX_API_TIMEOUT}s")
    except Exception as e:
        raise ValueError(f" No Data Found / Invalid parameters : MCX error:{e}")
    return data_df


def get_option_chain(commodity:str = 'CRUDEOIL', expiry:str = '15NOV2023', retry_count:int = 3) -> pd.DataFrame:
    """
    get live option chain from MCX site, the expiry date is different for different commodity
    :param commodity: any of the list ['CRUDEOIL', 'COPPER', 'GOLD', 'GOLDM', 'NATURALGAS', 'SILVER', 'SILVERM', 'ZINC']
    :param expiry: in the format od 'DDMMMYYYY' eg:'15NOV2023'
    :param retry_count: number of retries on connection errors
    :return: panda dataframe
    """
    import time
    import urllib3
    # Suppress SSL warnings for MCX API (known to have SSL issues)
    urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
    
    headers = get_headers(use_for='option-chain')
    url = "https://www.mcxindia.com/backpage.aspx/GetOptionChain"
    payload_param = {'Commodity':f'{commodity}','Expiry':f'{expiry}'}
    payload = f"{payload_param}"
    
    last_error = None
    for attempt in range(retry_count):
        try:
            # Add timeout and disable SSL verification for problematic MCX API
            response = requests.request(
                "POST", 
                url, 
                headers=headers, 
                data=payload, 
                timeout=10,
                verify=False  # MCX API has SSL issues
            )
            data_dict = response.json()
            data_df = pd.DataFrame.from_dict(data_dict['d']['Data'])
            drop_cols = [c for c in ['ExtensionData', 'PE_LTT', 'CE_LTT', 'LTT', 'Symbol'] if c in data_df.columns]
            if drop_cols:
                data_df.drop(columns=drop_cols, inplace=True)
            # keep rows with any activity
            if 'CE_OpenInterest' in data_df.columns and 'PE_OpenInterest' in data_df.columns:
                data_df = data_df[(data_df['CE_OpenInterest']>0) | (data_df['PE_OpenInterest']>0)].copy()
            
            data_df.reset_index(inplace=True)
            if 'index' in data_df.columns:
                data_df.drop(columns='index', inplace=True)
            return data_df
            
        except (requests.exceptions.ConnectionError, 
                requests.exceptions.Timeout,
                requests.exceptions.SSLError) as e:
            last_error = e
            if attempt < retry_count - 1:
                # Wait before retry (exponential backoff)
                wait_time = (attempt + 1) * 2
                time.sleep(wait_time)
                continue
            # Last attempt failed - return empty DataFrame instead of raising
            import warnings
            warnings.warn(f"MCX API unavailable after {retry_count} attempts: {e}. Returning empty option chain.")
            # Return empty DataFrame with expected structure
            return pd.DataFrame(columns=[
                'StrikePrice', 'CE_OpenInterest', 'CE_Volume', 'CE_LTP',
                'PE_OpenInterest', 'PE_Volume', 'PE_LTP'
            ])
        except Exception as e:
            # For other errors, return empty DataFrame too
            import warnings
            warnings.warn(f"MCX API error: {e}. Returning empty option chain.")
            return pd.DataFrame(columns=[
                'StrikePrice', 'CE_OpenInterest', 'CE_Volume', 'CE_LTP',
                'PE_OpenInterest', 'PE_Volume', 'PE_LTP'
            ])
    
    # Should never reach here, but return empty DataFrame
    return pd.DataFrame(columns=[
        'StrikePrice', 'CE_OpenInterest', 'CE_Volume', 'CE_LTP',
        'PE_OpenInterest', 'PE_Volume', 'PE_LTP'
    ])


def get_put_call_ratio(ratio_type:str = 'expiry_wise') -> pd.DataFrame:
    """
    get recent expiry wise put call ratio
    :param ratio_type: 'expiry_wise' or 'commodity_wise'
    :return: panda dataframe
    """
    if ratio_type =='expiry_wise':
        url = "https://www.mcxindia.com/backpage.aspx/GetExpirywisePutCallRatio"
    elif ratio_type =='commodity_wise':
        url = "https://www.mcxindia.com/backpage.aspx/GetCommoditywisePutCallRatio"
    else:
        raise ValueError(" Please apply valid ratio type")
    payload = {}
    headers = get_headers(use_for='put-call-ratio')
    try:
        data_dict = requests.post(url, headers=headers, data=payload, timeout=MCX_API_TIMEOUT).json()
        data_df = pd.DataFrame.from_dict(data_dict['d']['Data'])
        data_df.drop(columns=['ExtensionData', 'Date'], inplace=True)
    except requests.exceptions.Timeout:
        logger.warning(f"MCX API timeout for get_put_call_ratio")
        raise ValueError(f"MCX API timeout - request took longer than {MCX_API_TIMEOUT}s")
    except Exception as e:
        raise ValueError(f" call put ratio data not found / Invalid request  : MCX error:{e}")
    return data_df


def get_category_wise_turnover(year:int = 2023, month_number:int = 9) -> pd.DataFrame:
    """
    get the category wise turnover data
    :param year: int format : YYYY
    :param month_number: int between (1 to 12)
    :return: pandas dataframe
    """
    month_long = calendar.month_name[month_number].lower()
    month_short = calendar.month_abbr[month_number].lower()
    try:
        url=f"https://www.mcxindia.com/docs/default-source/market-data/historicaldata/{str(year)}/{month_long}/" \
            f"category-wise-turnover-{month_short}-{str(year)}.xlsx"
        data_df = pd.read_excel(url, skiprows=2, skipfooter=9)
    except Exception as e:
        raise ValueError(f" apply valid parameter : MCX error:{e}")
    return data_df


def get_category_wise_oi(year:int = 2023, month_number:int = 9) -> pd.DataFrame:
    """
    get the category wise open interest data
    :param year: int format : YYYY
    :param month_number: int between (1 to 12)
    :return: pandas dataframe
    """
    month_long = calendar.month_name[month_number].lower()
    month_short = calendar.month_abbr[month_number].lower()
    try:
        url = f"https://www.mcxindia.com/docs/default-source/market-data/historicaldata/{str(year)}/{month_long}/" \
              f"category-wise-oi-{month_short}-{str(year)}.xlsx"
        data_df = pd.read_excel(url, skiprows=3, skipfooter=8)
    except Exception as e:
        raise ValueError(f" apply valid parameter : MCX error:{e}")
    data_df.columns = ['Date', 'Commodity', 'Instrument', 'Open Interest', 'FPOs/ Farmers(Long OI)',
                       'FPOs/ Farmers(Short OI)', 'VCPs/ Hedger(Long OI)', 'VCPs/ Hedger(Short OI)',
                       'Proprietary traders(Long OI)', 'Proprietary traders(Short OI)',
                       'Domestic Financial institutional investors(Long OI)',
                       'Domestic Financial institutional investors(Short OI)', 'Foreign Participants(Long OI)',
                       'Foreign Participants(Short OI)', 'Others(Long OI)', 'Others(Short OI)']
    return data_df


def get_ccl_delivery(year:int = 2023, month_number:int = 9) -> pd.DataFrame:
    """
    get the ccl delivery data
    :param year: int format : YYYY
    :param month_number: int between (1 to 12)
    :return: pandas dataframe
    """
    month_long = calendar.month_name[month_number].lower()
    month_short = calendar.month_abbr[month_number].lower()
    try:
        url=f"https://www.mcxindia.com/docs/default-source/market-data/historicaldata/{str(year)}/{month_long}/" \
            f"ccl_delivery.xlsx"
        data_df = pd.read_excel(url)
    except Exception as e:
        raise ValueError(f" apply valid parameter : MCX error:{e}")
    data_df.dropna(inplace=True)
    data_df.reset_index(inplace=True)
    data_df.drop(columns='index', inplace=True)
    return data_df


def get_trading_statistics(year:int = 2023, month_number:int = 9) -> pd.DataFrame:
    """
    get the trading statistics data from MCX
    :param year: int format : YYYY
    :param month_number: int between (1 to 12)
    :return: pandas dataframe
    """
    month_long = calendar.month_name[month_number].lower()
    month_short = calendar.month_abbr[month_number].lower()
    try:
        url=f"https://www.mcxindia.com/docs/default-source/market-data/historicaldata/{str(year)}/{month_long}/" \
            f"trading-statistics-{month_short}-{str(year)}.xlsx"
        data_df = pd.read_excel(url, skipfooter=5)
    except Exception as e:
        raise ValueError(f" apply valid parameter : MCX error:{e}")
    data_df.rename(columns={"Mode of Trading (% of Turnover)": "Mode of ALGO Trading (% of Turnover)",
                    "Unnamed: 25": "Mode of Non-ALGO Trading (% of Turnover)"},inplace=True)
    data_df.dropna(inplace=True)
    data_df.reset_index(inplace=True)
    data_df.drop(columns='index', inplace=True)
    return data_df


# if __name__ == '__main__':
#     df = get_recent_expires(commodity='COPPE')
#     print(df.columns)
#     print(df)



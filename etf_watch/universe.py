# Curated from public broad-index ETF lists used by the reference projects.
# Membership is a research watchlist, not proof of a current national-team holding.
TARGETS = [
    ("510300", "沪深300ETF华泰柏瑞", "SSE", "沪深300"),
    ("510310", "沪深300ETF易方达", "SSE", "沪深300"),
    ("510330", "沪深300ETF华夏", "SSE", "沪深300"),
    ("159919", "沪深300ETF嘉实", "SZSE", "沪深300"),
    ("515330", "沪深300ETF天弘", "SSE", "沪深300"),
    ("510050", "上证50ETF华夏", "SSE", "上证50"),
    ("510100", "上证50ETF易方达", "SSE", "上证50"),
    ("510500", "中证500ETF南方", "SSE", "中证500"),
    ("512500", "中证500ETF华夏", "SSE", "中证500"),
    ("159922", "中证500ETF嘉实", "SZSE", "中证500"),
    ("512100", "中证1000ETF南方", "SSE", "中证1000"),
    ("159845", "中证1000ETF华夏", "SZSE", "中证1000"),
    ("560010", "中证1000ETF广发", "SSE", "中证1000"),
    ("159629", "中证1000ETF富国", "SZSE", "中证1000"),
    ("159633", "中证1000ETF易方达", "SZSE", "中证1000"),
    ("159915", "创业板ETF易方达", "SZSE", "创业板"),
    ("159952", "创业板ETF广发", "SZSE", "创业板"),
    ("159977", "创业板ETF天弘", "SZSE", "创业板"),
    ("159949", "创业板ETF华安", "SZSE", "创业板"),
    ("588080", "科创50ETF易方达", "SSE", "科创50"),
    ("588050", "科创50ETF工银", "SSE", "科创50"),
    ("588000", "科创50ETF华夏", "SSE", "科创50"),
    ("563360", "A500ETF华泰柏瑞", "SSE", "中证A500"),
    ("512050", "A500ETF华夏", "SSE", "中证A500"),
    ("563800", "A500ETF广发", "SSE", "中证A500"),
    ("563220", "A500ETF富国", "SSE", "中证A500"),
    ("159338", "中证A500ETF国泰", "SZSE", "中证A500"),
    ("159352", "A500ETF南方", "SZSE", "中证A500"),
    ("159361", "A500ETF易方达", "SZSE", "中证A500"),
    ("159351", "A500ETF嘉实", "SZSE", "中证A500"),
    ("510180", "上证180ETF华安", "SSE", "上证180"),
    ("510230", "金融ETF国泰", "SSE", "上证180金融"),
    ("159901", "深证100ETF易方达", "SZSE", "深证100"),
    ("515800", "中证800ETF汇添富", "SSE", "中证800"),
    ("560050", "MSCI中国A50ETF汇添富", "SSE", "MSCI中国A50"),
]


def universe_rows():
    return [{
        "code": code, "name": name, "exchange": exchange, "index_name": index,
        "list_type": "broad_proxy", "source": "curated_watchlist",
    } for code, name, exchange, index in TARGETS]

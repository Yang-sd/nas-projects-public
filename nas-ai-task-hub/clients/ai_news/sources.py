from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Iterable
from urllib.parse import urlsplit


SOURCE_KINDS = {
    "government",
    "public_media",
    "state_agency",
    "commercial_media",
    "open_aggregator",
}
REVIEW_STATES = {"provisional", "verified", "blocked"}

# These feeds have source-specific extraction paths that are currently tested
# as complete, storable article bodies. Other sources remain in the registry
# for audit history but are disabled in production full-text-only mode.
FULL_TEXT_SOURCE_ALLOWLIST = frozenset({"global-voices-en", "eu-commission"})


@dataclass(frozen=True)
class SourcePolicy:
    id: str
    name: str
    country_code: str
    kind: str
    feed_url: str
    homepage_url: str
    terms_url: str
    robots_url: str
    review_state: str
    allow_fetch: bool
    allow_metadata_storage: bool
    allow_summary_display: bool
    allow_full_text_storage: bool
    allow_commercial_use: bool
    attribution_required: bool
    retention_days: int | None
    notes: str = ""
    adapter: str = "rss"
    endpoint_url: str = ""
    allow_full_text_display: bool = False
    full_text_license: str = ""
    ownership_nature: str = ""
    service_audience: str = "general_public"
    official_identity: str = ""
    allow_source_media: bool = True
    feed_full_text: bool = False

    def __post_init__(self) -> None:
        if self.kind not in SOURCE_KINDS:
            raise ValueError(f"Unsupported source kind: {self.kind}")
        if self.review_state not in REVIEW_STATES:
            raise ValueError(f"Unsupported review state: {self.review_state}")
        if self.retention_days is not None and self.retention_days < 1:
            raise ValueError("retention_days must be positive")
        if self.allow_full_text_display and not self.allow_full_text_storage:
            raise ValueError("Full-text display requires full-text storage permission")
        if self.feed_full_text and not (
            self.allow_full_text_storage and self.allow_full_text_display
        ):
            raise ValueError("Feed full text requires storage and display permission")
        if not self.ownership_nature:
            ownership = {
                "government": "government_owned",
                "public_media": "public_service",
                "state_agency": "state_owned",
                "commercial_media": "private_commercial",
                "open_aggregator": "platform_operator",
            }[self.kind]
            object.__setattr__(self, "ownership_nature", ownership)
        if not self.official_identity:
            identity = {
                "government": "official_government",
                "public_media": "public_broadcaster",
                "state_agency": "official_state_agency",
                "commercial_media": "editorial_media",
                "open_aggregator": "aggregator",
            }[self.kind]
            object.__setattr__(self, "official_identity", identity)
        for value in (
            self.feed_url,
            self.homepage_url,
            self.terms_url,
            self.robots_url,
            self.endpoint_url,
        ):
            if value and not value.startswith("https://"):
                raise ValueError("Source policy URLs must use HTTPS")

    def as_record(self) -> dict[str, object]:
        return asdict(self)


class SourceRegistry:
    def __init__(self, sources: Iterable[SourcePolicy]):
        self._sources = tuple(sources)
        self._by_id = {source.id: source for source in self._sources}
        feeds = [source.feed_url for source in self._sources if source.feed_url]
        self._by_feed = {
            source.feed_url: source for source in self._sources if source.feed_url
        }
        if len(self._by_feed) != len(feeds):
            raise ValueError("Source feed URLs must be unique")
        identifiers = {source.id for source in self._sources}
        if len(identifiers) != len(self._sources):
            raise ValueError("Source identifiers must be unique")

    def policy_for_feed(self, feed_url: str) -> SourcePolicy | None:
        return self._by_feed.get(feed_url)

    def policy_for_id(self, source_id: str) -> SourcePolicy | None:
        return self._by_id.get(source_id)

    def coverage(self, feed_urls: Iterable[str]) -> dict[str, object]:
        requested = tuple(dict.fromkeys(feed_urls))
        policies = [self._by_feed[url] for url in requested if url in self._by_feed]
        return {
            "configured": len(requested),
            "registered": len(policies),
            "verified": sum(source.review_state == "verified" for source in policies),
            "provisional": sum(source.review_state == "provisional" for source in policies),
            "blocked": sum(source.review_state == "blocked" for source in policies),
            "unregisteredFeeds": [url for url in requested if url not in self._by_feed],
        }

    def records(self) -> list[dict[str, object]]:
        return [source.as_record() for source in self._sources]

    def enabled_feed_urls(self) -> tuple[str, ...]:
        return tuple(
            source.feed_url
            for source in self._sources
            if source.feed_url and source.allow_fetch
        )

    def full_text_source_ids(self) -> tuple[str, ...]:
        return tuple(
            source.id
            for source in self._sources
            if source.id in FULL_TEXT_SOURCE_ALLOWLIST
            and source.allow_fetch
            and source.allow_full_text_storage
            and source.allow_full_text_display
        )

    def matrix_summary(self) -> dict[str, object]:
        return {
            "sources": len(self._sources),
            "countries": len({source.country_code for source in self._sources}),
            "kinds": sorted({source.kind for source in self._sources}),
            "reviewStates": {
                state: sum(source.review_state == state for source in self._sources)
                for state in sorted(REVIEW_STATES)
            },
        }


@dataclass(frozen=True)
class FeedSpec:
    id: str
    source_id: str
    url: str
    adapter: str
    enabled: bool = False


@dataclass(frozen=True)
class FetchPolicy:
    interval_seconds: int = 1800
    maximum_bytes: int = 2_000_000
    maximum_items: int = 100
    retain_full_text: bool = False


@dataclass(frozen=True)
class SourceHealth:
    source_id: str
    consecutive_failures: int = 0
    last_success_at: str | None = None
    last_error_code: str | None = None
    next_attempt_at: str | None = None


def _candidate(
    identifier: str,
    name: str,
    country_code: str,
    kind: str,
    homepage_url: str,
    *,
    feed_url: str = "",
    endpoint_url: str = "",
    adapter: str = "rss",
) -> SourcePolicy:
    parsed = urlsplit(homepage_url)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    return SourcePolicy(
        id=identifier,
        name=name,
        country_code=country_code,
        kind=kind,
        feed_url=feed_url,
        homepage_url=homepage_url,
        terms_url=homepage_url,
        robots_url=origin + "/robots.txt",
        review_state="provisional",
        allow_fetch=False,
        allow_metadata_storage=True,
        allow_summary_display=False,
        allow_full_text_storage=False,
        allow_commercial_use=False,
        attribution_required=True,
        retention_days=30,
        notes="Registry candidate only; enable after a dated terms and robots review.",
        adapter=adapter,
        endpoint_url=endpoint_url,
    )


def _enabled_feed(
    identifier: str,
    name: str,
    country_code: str,
    kind: str,
    feed_url: str,
    homepage_url: str,
    *,
    terms_url: str = "",
    full_text_license: str = "",
    allow_commercial_use: bool = False,
    allow_source_media: bool = True,
    feed_full_text: bool = False,
    ownership_nature: str = "",
    official_identity: str = "",
) -> SourcePolicy:
    parsed = urlsplit(homepage_url)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    return SourcePolicy(
        id=identifier,
        name=name,
        country_code=country_code,
        kind=kind,
        feed_url=feed_url,
        homepage_url=homepage_url,
        terms_url=terms_url or homepage_url,
        robots_url=origin + "/robots.txt",
        review_state="provisional",
        allow_fetch=True,
        allow_metadata_storage=True,
        allow_summary_display=True,
        allow_full_text_storage=bool(full_text_license),
        allow_commercial_use=allow_commercial_use,
        attribution_required=True,
        retention_days=30,
        notes=(
            "RSS/Atom metadata and excerpt ingestion enabled; preserve attribution "
            + (
                f"Full-text storage and display permitted under {full_text_license}; "
                "preserve attribution and exclude third-party media."
                if full_text_license
                else "and do not republish full text or source media."
            )
        ),
        allow_full_text_display=bool(full_text_license),
        full_text_license=full_text_license,
        allow_source_media=allow_source_media,
        feed_full_text=feed_full_text,
        ownership_nature=ownership_nature,
        official_identity=official_identity,
    )


# The initial product matrix is deliberately disabled. A candidate can only be
# enabled after a dated terms/robots review changes its policy explicitly.
MATRIX_SOURCE_POLICIES = (
    _candidate("global-gdelt", "GDELT", "GLOBAL", "open_aggregator", "https://www.gdeltproject.org/", endpoint_url="https://api.gdeltproject.org/api/v2/doc/doc", adapter="gdelt"),
    _candidate("us-federal-register", "Federal Register", "US", "government", "https://www.federalregister.gov/", endpoint_url="https://www.federalregister.gov/api/v1/documents.json", adapter="government_json"),
    _candidate("us-state-department", "U.S. Department of State", "US", "government", "https://www.state.gov/"),
    _candidate("gb-govuk", "GOV.UK", "GB", "government", "https://www.gov.uk/", endpoint_url="https://www.gov.uk/api/content", adapter="government_json"),
    _candidate("gb-bbc-world", "BBC World", "GB", "public_media", "https://www.bbc.com/news/world", feed_url="https://feeds.bbci.co.uk/news/world/rss.xml"),
    _candidate("ca-government-news", "Government of Canada News", "CA", "government", "https://www.canada.ca/en/news.html"),
    _candidate("ca-cbc", "CBC News", "CA", "public_media", "https://www.cbc.ca/news"),
    _candidate("au-government-news", "Australian Government News", "AU", "government", "https://www.australia.gov.au/"),
    _candidate("au-abc", "ABC News Australia", "AU", "public_media", "https://www.abc.net.au/news/"),
    _candidate("nz-beehive", "New Zealand Beehive", "NZ", "government", "https://www.beehive.govt.nz/"),
    _candidate("nz-rnz", "Radio New Zealand", "NZ", "public_media", "https://www.rnz.co.nz/news"),
    _candidate("jp-kantei", "Prime Minister's Office of Japan", "JP", "government", "https://japan.kantei.go.jp/"),
    _candidate("jp-nhk", "NHK News", "JP", "public_media", "https://www3.nhk.or.jp/news/", feed_url="https://www3.nhk.or.jp/rss/news/cat0.xml"),
    _candidate("kr-korea-net", "Korea.net", "KR", "government", "https://www.korea.net/"),
    _candidate("kr-kbs", "KBS World", "KR", "public_media", "https://world.kbs.co.kr/"),
    _candidate("sg-gov", "Government of Singapore", "SG", "government", "https://www.gov.sg/"),
    _candidate("sg-cna", "Channel News Asia", "SG", "public_media", "https://www.channelnewsasia.com/"),
    _candidate("in-pib", "Press Information Bureau India", "IN", "government", "https://pib.gov.in/"),
    _candidate("in-dd-news", "DD News", "IN", "public_media", "https://ddnews.gov.in/"),
    _candidate("de-bundesregierung", "German Federal Government", "DE", "government", "https://www.bundesregierung.de/"),
    _candidate("de-dw", "Deutsche Welle", "DE", "public_media", "https://www.dw.com/"),
    _candidate("fr-government", "French Government", "FR", "government", "https://www.gouvernement.fr/"),
    _candidate("fr-france24", "France 24", "FR", "public_media", "https://www.france24.com/"),
    _candidate("br-government", "Government of Brazil", "BR", "government", "https://www.gov.br/"),
    _candidate("br-agencia-brasil", "Agencia Brasil", "BR", "state_agency", "https://agenciabrasil.ebc.com.br/"),
    _candidate("za-government", "South African Government", "ZA", "government", "https://www.gov.za/"),
    _candidate("za-sabc", "SABC News", "ZA", "public_media", "https://www.sabcnews.com/"),
    _candidate("mx-government", "Government of Mexico", "MX", "government", "https://www.gob.mx/"),
    _candidate("mx-canal-once", "Canal Once", "MX", "public_media", "https://canalonce.mx/"),
    _candidate("id-government", "Indonesia.go.id", "ID", "government", "https://indonesia.go.id/"),
    _candidate("id-antara", "ANTARA News", "ID", "state_agency", "https://en.antaranews.com/"),
    _candidate("es-lamoncloa", "La Moncloa", "ES", "government", "https://www.lamoncloa.gob.es/"),
    _candidate("es-rtve", "RTVE Noticias", "ES", "public_media", "https://www.rtve.es/noticias/"),
    _candidate("it-government", "Italian Government", "IT", "government", "https://www.governo.it/"),
    _candidate("it-rai-news", "RaiNews", "IT", "public_media", "https://www.rainews.it/"),
    _candidate("nl-government", "Government of the Netherlands", "NL", "government", "https://www.government.nl/"),
    _candidate("nl-nos", "NOS", "NL", "public_media", "https://nos.nl/"),
    _candidate("se-government", "Government Offices of Sweden", "SE", "government", "https://www.government.se/"),
    _candidate("se-radio", "Sveriges Radio", "SE", "public_media", "https://www.sverigesradio.se/"),
    _candidate("no-government", "Government of Norway", "NO", "government", "https://www.regjeringen.no/"),
    _candidate("no-nrk", "NRK", "NO", "public_media", "https://www.nrk.no/"),
    _candidate("fi-government", "Finnish Government", "FI", "government", "https://valtioneuvosto.fi/en/frontpage"),
    _candidate("fi-yle", "Yle News", "FI", "public_media", "https://yle.fi/news"),
    _candidate("dk-government", "Government of Denmark", "DK", "government", "https://denmark.dk/"),
    _candidate("dk-dr", "DR News", "DK", "public_media", "https://www.dr.dk/nyheder"),
    _candidate("ch-federal-council", "Swiss Federal Council", "CH", "government", "https://www.admin.ch/gov/en/start.html"),
    _candidate("ch-swissinfo", "SWI swissinfo.ch", "CH", "public_media", "https://www.swissinfo.ch/eng/"),
    _candidate("ie-government", "Government of Ireland", "IE", "government", "https://www.gov.ie/"),
    _candidate("ie-rte", "RTE News", "IE", "public_media", "https://www.rte.ie/news/"),
    _candidate("ph-pna", "Philippine News Agency", "PH", "state_agency", "https://www.pna.gov.ph/"),
    _candidate("my-bernama", "BERNAMA", "MY", "state_agency", "https://www.bernama.com/"),
)


GLOBAL_ENABLED_SOURCE_POLICIES = (
    _enabled_feed("ca-cbc", "CBC World", "CA", "public_media", "https://www.cbc.ca/webfeed/rss/rss-world", "https://www.cbc.ca/news/world"),
    _enabled_feed("de-dw", "Deutsche Welle", "DE", "public_media", "https://rss.dw.com/rdf/rss-en-top", "https://www.dw.com/"),
    _enabled_feed("fr-france24", "France 24", "FR", "public_media", "https://www.france24.com/en/rss", "https://www.france24.com/en/"),
    _enabled_feed(
        "global-voices-en",
        "Global Voices English",
        "GLOBAL",
        "commercial_media",
        "https://globalvoices.org/feed/",
        "https://globalvoices.org/",
        terms_url="https://globalvoices.org/about/global-voices-attribution-policy/",
        full_text_license="Creative Commons Attribution 3.0 (CC BY 3.0)",
        allow_commercial_use=True,
        allow_source_media=False,
        feed_full_text=True,
        ownership_nature="independent_nonprofit_media",
        official_identity="independent_editorial",
    ),
    _enabled_feed("qa-aljazeera", "Al Jazeera English", "QA", "public_media", "https://www.aljazeera.com/xml/rss/all.xml", "https://www.aljazeera.com/"),
    _enabled_feed(
        "za-conversation-africa",
        "The Conversation Africa",
        "ZA",
        "commercial_media",
        "https://theconversation.com/africa/articles.atom",
        "https://theconversation.com/africa",
        terms_url="https://theconversation.com/africa/republishing-guidelines",
        full_text_license="The Conversation Creative Commons republishing terms",
    ),
    _enabled_feed("id-antara", "ANTARA News", "ID", "state_agency", "https://en.antaranews.com/rss/news.xml", "https://en.antaranews.com/"),
    _enabled_feed("nl-nos", "NOS News", "NL", "public_media", "https://feeds.nos.nl/nosnieuwsalgemeen", "https://nos.nl/"),
    _enabled_feed("fi-yle", "Yle News", "FI", "public_media", "https://yle.fi/rss/news", "https://yle.fi/news"),
    _enabled_feed("ie-rte", "RTE News", "IE", "public_media", "https://www.rte.ie/feeds/rss/?index=/news/", "https://www.rte.ie/news/"),
    _enabled_feed("global-who", "World Health Organization", "GLOBAL", "government", "https://www.who.int/rss-feeds/news-english.xml", "https://www.who.int/news/"),
    _enabled_feed(
        "us-nasa",
        "NASA News",
        "US",
        "government",
        "https://www.nasa.gov/news-release/feed/",
        "https://www.nasa.gov/news/",
        terms_url="https://www.nasa.gov/nasa-brand-center/images-and-media/",
        full_text_license="NASA Media Usage Guidelines",
    ),
    _enabled_feed(
        "gb-govuk",
        "GOV.UK News",
        "GB",
        "government",
        "https://www.gov.uk/search/news-and-communications.atom",
        "https://www.gov.uk/search/news-and-communications",
        terms_url="https://www.gov.uk/help/terms-conditions",
        full_text_license="Open Government Licence",
    ),
    _enabled_feed(
        "eu-commission",
        "European Commission Press",
        "EU",
        "government",
        "https://ec.europa.eu/commission/presscorner/api/rss?language=en",
        "https://ec.europa.eu/commission/presscorner/home/en",
        terms_url="https://commission.europa.eu/legal-notice_en",
        full_text_license="Creative Commons Attribution 4.0",
    ),
    _enabled_feed("no-nrk", "NRK Top Stories", "NO", "public_media", "https://www.nrk.no/toppsaker.rss", "https://www.nrk.no/"),
    _enabled_feed("dk-dr", "DR News", "DK", "public_media", "https://www.dr.dk/nyheder/service/feeds/allenyheder", "https://www.dr.dk/nyheder"),
    _enabled_feed("it-rai-news", "RaiNews", "IT", "public_media", "https://www.rainews.it/rss/tutti", "https://www.rainews.it/"),
    _enabled_feed("se-radio", "Sveriges Radio Ekot", "SE", "public_media", "https://api.sr.se/api/rss/program/83?format=145", "https://sverigesradio.se/ekot"),
    _enabled_feed("br-agencia-brasil", "Agencia Brasil", "BR", "state_agency", "https://agenciabrasil.ebc.com.br/rss/ultimasnoticias/feed.xml", "https://agenciabrasil.ebc.com.br/"),
    _enabled_feed(
        "kr-yonhap",
        "Yonhap News Agency",
        "KR",
        "state_agency",
        "https://en.yna.co.kr/RSS/news.xml",
        "https://en.yna.co.kr/",
        terms_url="https://en.yna.co.kr/aboutus/copyright",
    ),
    _enabled_feed(
        "au-abc",
        "ABC News Australia",
        "AU",
        "public_media",
        "https://www.abc.net.au/news/feed/51120/rss.xml",
        "https://www.abc.net.au/news/",
    ),
    _enabled_feed(
        "jp-japan-times",
        "The Japan Times",
        "JP",
        "commercial_media",
        "https://www.japantimes.co.jp/feed/",
        "https://www.japantimes.co.jp/",
        terms_url="https://www.japantimes.co.jp/about-us/terms-and-conditions/",
    ),
    _enabled_feed(
        "gb-guardian-world",
        "The Guardian World",
        "GB",
        "commercial_media",
        "https://www.theguardian.com/world/rss",
        "https://www.theguardian.com/world",
        terms_url="https://www.theguardian.com/help/terms-of-service",
    ),
    _enabled_feed(
        "vn-vnexpress",
        "VnExpress International",
        "VN",
        "commercial_media",
        "https://e.vnexpress.net/rss/news.rss",
        "https://e.vnexpress.net/",
    ),
    _enabled_feed(
        "vn-vietnam-news",
        "Viet Nam News",
        "VN",
        "state_agency",
        "https://vietnamnews.vn/rss/world.rss",
        "https://vietnamnews.vn/",
    ),
    _enabled_feed(
        "th-bangkok-post",
        "Bangkok Post",
        "TH",
        "commercial_media",
        "https://www.bangkokpost.com/rss/data/topstories.xml",
        "https://www.bangkokpost.com/",
    ),
    _enabled_feed(
        "global-un-news",
        "United Nations News",
        "GLOBAL",
        "government",
        "https://news.un.org/feed/subscribe/en/news/all/rss.xml",
        "https://news.un.org/en/",
    ),
    _enabled_feed(
        "ua-ukrinform",
        "Ukrinform",
        "UA",
        "state_agency",
        "https://www.ukrinform.net/rss/block-lastnews",
        "https://www.ukrinform.net/",
    ),
    _enabled_feed(
        "ng-premium-times",
        "Premium Times Nigeria",
        "NG",
        "commercial_media",
        "https://www.premiumtimesng.com/feed",
        "https://www.premiumtimesng.com/",
    ),
    _enabled_feed(
        "nz-beehive",
        "New Zealand Beehive",
        "NZ",
        "government",
        "https://www.beehive.govt.nz/rss.xml",
        "https://www.beehive.govt.nz/",
    ),
    _enabled_feed(
        "fr-rfi",
        "Radio France Internationale",
        "FR",
        "public_media",
        "https://www.rfi.fr/en/rss",
        "https://www.rfi.fr/en/",
    ),
    _enabled_feed(
        "uy-mercopress",
        "MercoPress",
        "UY",
        "commercial_media",
        "https://en.mercopress.com/rss",
        "https://en.mercopress.com/",
    ),
    _enabled_feed(
        "ee-err",
        "ERR News",
        "EE",
        "public_media",
        "https://news.err.ee/rss",
        "https://news.err.ee/",
    ),
    _enabled_feed(
        "lt-lrt",
        "LRT English",
        "LT",
        "public_media",
        "https://www.lrt.lt/en/news-in-english?rss",
        "https://www.lrt.lt/en/",
    ),
    _enabled_feed(
        "lv-lsm",
        "LSM English",
        "LV",
        "public_media",
        "https://eng.lsm.lv/rss/",
        "https://eng.lsm.lv/",
    ),
    _enabled_feed(
        "pt-rtp",
        "RTP Noticias",
        "PT",
        "public_media",
        "https://www.rtp.pt/noticias/rss",
        "https://www.rtp.pt/noticias/",
    ),
    _enabled_feed(
        "ru-moscow-times",
        "The Moscow Times",
        "RU",
        "commercial_media",
        "https://www.themoscowtimes.com/rss/news",
        "https://www.themoscowtimes.com/",
    ),
    _enabled_feed(
        "in-pib",
        "Press Information Bureau India",
        "IN",
        "government",
        "https://pib.gov.in/RssMain.aspx?ModId=6&Lang=1&Regid=3",
        "https://pib.gov.in/",
    ),
)

GLOBAL_ENABLED_SOURCE_IDS = {source.id for source in GLOBAL_ENABLED_SOURCE_POLICIES}


# These entries describe the feeds enabled by default. They deliberately remain
# provisional until a dated human review records the exact terms and evidence.
DEFAULT_SOURCE_REGISTRY = SourceRegistry(
    (
        SourcePolicy(
            id="npr-world",
            name="NPR World",
            country_code="US",
            kind="public_media",
            feed_url="https://feeds.npr.org/1004/rss.xml",
            homepage_url="https://www.npr.org/sections/world/",
            terms_url="https://www.npr.org/about-npr/179876898/terms-of-use",
            robots_url="https://www.npr.org/robots.txt",
            review_state="provisional",
            allow_fetch=True,
            allow_metadata_storage=True,
            allow_summary_display=True,
            allow_full_text_storage=False,
            allow_commercial_use=False,
            attribution_required=True,
            retention_days=30,
            notes="Private validation only; retain title, URL, feed excerpt and derived summary.",
        ),
        SourcePolicy(
            id="techcrunch-main",
            name="TechCrunch",
            country_code="US",
            kind="commercial_media",
            feed_url="https://techcrunch.com/feed/",
            homepage_url="https://techcrunch.com/",
            terms_url="https://legal.yahoo.com/us/en/yahoo/terms/product-atos/index.html",
            robots_url="https://techcrunch.com/robots.txt",
            review_state="provisional",
            allow_fetch=True,
            allow_metadata_storage=True,
            allow_summary_display=True,
            allow_full_text_storage=False,
            allow_commercial_use=False,
            attribution_required=True,
            retention_days=30,
            notes="Private validation only; do not republish full article text.",
        ),
        SourcePolicy(
            id="chinanews-scroll",
            name="China News Service",
            country_code="CN",
            kind="state_agency",
            feed_url="https://www.chinanews.com.cn/rss/scroll-news.xml",
            homepage_url="https://www.chinanews.com.cn/",
            terms_url="https://www.chinanews.com.cn/",
            robots_url="https://www.chinanews.com.cn/robots.txt",
            review_state="provisional",
            allow_fetch=True,
            allow_metadata_storage=True,
            allow_summary_display=True,
            allow_full_text_storage=False,
            allow_commercial_use=False,
            attribution_required=True,
            retention_days=30,
            notes="Terms evidence needs a dated manual review before any public release.",
        ),
        *GLOBAL_ENABLED_SOURCE_POLICIES,
        *(
            source
            for source in MATRIX_SOURCE_POLICIES
            if source.id not in GLOBAL_ENABLED_SOURCE_IDS
        ),
    )
)

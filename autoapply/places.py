"""Where a role is, read out of whatever the posting wrote.

Boards write one place a dozen ways -- "Toronto, ON, Canada", "CAN: Toronto",
"CA-Ontario-Toronto" -- and several places in one line. The dashboard groups
and filters on country and city, so this turns the line into a list of both.
A place it cannot name is left out rather than guessed at.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Dict, List, Optional

_COUNTRIES = """
Canada:CA,CAN
United States:US,USA,U.S.,U.S.A.,United States of America,America
United Kingdom:UK,GB,GBR,U.K.,Great Britain,England,Scotland,Wales,Northern Ireland
Ireland:IE,IRL
France:FR,FRA
Germany:DE,DEU,Deutschland
Netherlands:NL,NLD,The Netherlands,Holland
Belgium:BE,BEL
Switzerland:CH,CHE
Austria:AT,AUT
Spain:ES,ESP
Portugal:PT,PRT
Italy:IT,ITA
Sweden:SE,SWE
Norway:NO,NOR
Denmark:DK,DNK
Finland:FI,FIN
Iceland:IS,ISL
Poland:PL,POL
Czechia:CZ,CZE,Czech Republic
Hungary:HU,HUN
Romania:RO,ROU
Bulgaria:BG,BGR
Greece:GR,GRC
Serbia:RS,SRB
Croatia:HR,HRV
Slovenia:SI,SVN
Slovakia:SK,SVK
Estonia:EE,EST
Latvia:LV,LVA
Lithuania:LT,LTU
Ukraine:UA,UKR
Luxembourg:LU,LUX
Cyprus:CY,CYP
Malta:MT,MLT
Turkey:TR,TUR,Türkiye
Israel:IL,ISR
United Arab Emirates:AE,ARE,UAE
Saudi Arabia:SA,SAU
Qatar:QA,QAT
Egypt:EG,EGY
South Africa:ZA,ZAF
Nigeria:NG,NGA
Kenya:KE,KEN
India:IN,IND
Pakistan:PK,PAK
Bangladesh:BD,BGD
Sri Lanka:LK,LKA
Indonesia:ID,IDN
Singapore:SG,SGP
Malaysia:MY,MYS
Thailand:TH,THA
Vietnam:VN,VNM,Viet Nam
Philippines:PH,PHL,The Philippines
China:CN,CHN
Hong Kong:HK,HKG
Taiwan:TW,TWN
Japan:JP,JPN
South Korea:KR,KOR,Korea,Republic of Korea
Australia:AU,AUS
New Zealand:NZ,NZL
Mexico:MX,MEX
Brazil:BR,BRA,Brasil
Argentina:AR,ARG
Chile:CL,CHL
Colombia:CO,COL
Peru:PE,PER
Costa Rica:CR,CRI
Uruguay:UY,URY
"""

_REGIONS = """
Canada:Ontario,ON;Quebec,QC,PQ;British Columbia,BC,B.C.;Alberta,AB;Manitoba,MB;Saskatchewan,SK;Nova Scotia,NS;New Brunswick,NB;Newfoundland and Labrador,NL,Newfoundland;Prince Edward Island,PE,PEI;Yukon,YT;Northwest Territories,NT;Nunavut,NU
United States:Alabama,AL;Alaska,AK;Arizona,AZ;Arkansas,AR;California,CA;Colorado,CO;Connecticut,CT;Delaware,DE;District of Columbia,DC,D.C.;Florida,FL;Georgia,GA;Hawaii,HI;Idaho,ID;Illinois,IL;Indiana,IN;Iowa,IA;Kansas,KS;Kentucky,KY;Louisiana,LA;Maine,ME;Maryland,MD;Massachusetts,MA;Michigan,MI;Minnesota,MN;Mississippi,MS;Missouri,MO;Montana,MT;Nebraska,NE;Nevada,NV;New Hampshire,NH;New Jersey,NJ;New Mexico,NM;New York State,NY;North Carolina,NC;North Dakota,ND;Ohio,OH;Oklahoma,OK;Oregon,OR;Pennsylvania,PA;Rhode Island,RI;South Carolina,SC;South Dakota,SD;Tennessee,TN;Texas,TX;Utah,UT;Vermont,VT;Virginia,VA;Washington State,WA;West Virginia,WV;Wisconsin,WI;Wyoming,WY
Australia:New South Wales,NSW;Victoria State,VIC;Queensland,QLD
"""

_CITIES = """
Canada:Vancouver;Toronto;Montreal;Ottawa;Calgary;Edmonton;Waterloo;Kitchener;Winnipeg;Quebec City;Halifax;Victoria;Burnaby;Surrey;Richmond;North Vancouver;West Vancouver;Coquitlam;Kelowna;Mississauga;Markham;Brampton;Vaughan;Oakville;Burlington;Hamilton;Guelph;Saskatoon;Regina;Fredericton;Saint-Laurent;Laval;Gatineau;St. Catharines;Kingston;Windsor;Richmond Hill;Kanata;Longueuil
United States:San Francisco,SF,San Francisco Bay Area,Bay Area;New York,New York City,NYC;Los Angeles;Palo Alto;Mountain View;Menlo Park;Santa Clara;San Jose;Sunnyvale;Cupertino;Redwood City;San Mateo;Oakland;Berkeley;San Diego;Irvine;Seattle;Bellevue;Redmond;Kirkland;Portland;Austin;Dallas;Houston;Denver;Boulder;Chicago;Boston;Atlanta;Miami;Philadelphia;Pittsburgh;Phoenix;Salt Lake City;Washington;Raleigh;Durham;Nashville;Detroit;Ann Arbor;Minneapolis;Brooklyn
United Kingdom:London;Manchester;Edinburgh;Cambridge;Oxford;Bristol;Birmingham;Leeds;Glasgow;Belfast
Ireland:Dublin;Cork;Galway
France:Paris;Lyon;Toulouse;Grenoble;Nice
Germany:Berlin;Munich,München;Hamburg;Frankfurt;Cologne,Köln;Stuttgart;Heidelberg;Karlsruhe
Netherlands:Amsterdam;Rotterdam;Eindhoven;Utrecht;Delft;The Hague
Belgium:Brussels
Switzerland:Zurich;Geneva;Lausanne;Basel;Zug
Austria:Vienna
Spain:Madrid;Barcelona;Valencia;Malaga
Portugal:Lisbon;Porto
Italy:Milan;Rome;Turin
Sweden:Stockholm;Gothenburg;Malmo
Norway:Oslo
Denmark:Copenhagen
Finland:Helsinki
Poland:Warsaw;Krakow;Wroclaw;Gdansk
Czechia:Prague;Brno
Hungary:Budapest
Romania:Bucharest;Cluj-Napoca
Bulgaria:Sofia
Greece:Athens
Serbia:Belgrade
Estonia:Tallinn
Lithuania:Vilnius
Israel:Tel Aviv,Tel Aviv-Yafo;Haifa;Jerusalem
United Arab Emirates:Dubai;Abu Dhabi
South Africa:Cape Town;Johannesburg
Nigeria:Lagos
Kenya:Nairobi
India:Bangalore,Bengaluru;Hyderabad;Mumbai;Pune;Chennai;Gurgaon,Gurugram;Noida;New Delhi,Delhi
Indonesia:Jakarta;Bandung;Surabaya;Yogyakarta;Bali;Tangerang
Singapore:Singapore
Malaysia:Kuala Lumpur;Penang
Thailand:Bangkok
Vietnam:Ho Chi Minh City;Hanoi
Philippines:Manila;Makati
China:Beijing;Shanghai;Shenzhen;Hangzhou;Guangzhou
Hong Kong:Hong Kong
Taiwan:Taipei;Hsinchu
Japan:Tokyo;Osaka;Kyoto
South Korea:Seoul
Australia:Sydney;Melbourne;Brisbane;Perth;Canberra;Adelaide
New Zealand:Auckland;Wellington
Mexico:Mexico City;Guadalajara;Monterrey
Brazil:Sao Paulo;Rio de Janeiro
Argentina:Buenos Aires
Chile:Santiago
Colombia:Bogota;Medellin
"""

# Names shared by two countries, where the word after the city decides.
_SHARED = {"London", "Waterloo", "Cambridge", "Vancouver", "Victoria", "Hamilton",
           "Richmond", "Birmingham", "Surrey", "Burlington", "Kingston", "Windsor",
           "Halifax", "Manchester", "Portland", "Oxford", "Dublin", "Paris",
           "Athens", "Rome", "Berlin", "Melbourne", "Perth", "Valencia",
           "Santiago", "Wellington", "Markham", "Richmond Hill", "Oakville"}


def _fold(text: str) -> str:
    flat = unicodedata.normalize("NFKD", text)
    return "".join(c for c in flat if not unicodedata.combining(c)).lower().strip()


def _table(block: str, by: str):
    for line in block.strip().splitlines():
        country, _, rest = line.partition(":")
        yield country, [names.split(",") for names in rest.split(by)]


# Short codes only count in capitals: "IN", "OR" and "ME" are also words.
_COUNTRY: Dict[str, str] = {}
_CODE: Dict[str, str] = {}
for _c, _groups in _table(_COUNTRIES, "\n"):
    _COUNTRY[_fold(_c)] = _c
    for _n in _groups[0]:
        (_CODE if re.fullmatch(r"[A-Z]{2,3}", _n) else _COUNTRY)[
            _n if re.fullmatch(r"[A-Z]{2,3}", _n) else _fold(_n)] = _c

_REGION: Dict[str, str] = {}
_REGION_CODE: Dict[str, str] = {}
for _c, _groups in _table(_REGIONS, ";"):
    for _names in _groups:
        for _n in _names:
            if re.fullmatch(r"[A-Z]{2,3}", _n):
                _REGION_CODE.setdefault(_n, _c)
            else:
                _REGION[_fold(_n)] = _c

_CITY: Dict[str, tuple] = {}
for _c, _groups in _table(_CITIES, ";"):
    for _names in _groups:
        for _n in _names:
            _CITY.setdefault(_fold(_n), (_names[0], _c))

_FILLER = re.compile(r"(?i)\b(office|hq|headquarters|metro|metropolitan|greater|"
                     r"area|region|hybrid|on-?site|in-?person|based|anywhere|"
                     r"within|friendly|eligible|only)\b")
_REMOTE = re.compile(r"(?i)\bremote(?:ly)?\b(?:-friendly)?(?: in\b| from\b)?")


def _tokens(segment: str) -> List[str]:
    segment = re.sub(r"^([A-Z]{2,3})-(?=[A-Z])", r"\1, ", segment.strip())
    if re.match(r"^[A-Z]{2,3}, \w+-\w", segment):        # CA, Ontario-Toronto
        segment = segment.replace("-", ", ")
    parts = re.split(r"[,:()&]|\s[-–—]\s|\s(?:and|or)\s", segment)
    out = []
    for p in parts:
        p = " ".join(_FILLER.sub(" ", p).split()).strip(" -–—.")
        if p:
            out.append(p)
    return out


def places(text: Optional[str]) -> List[dict]:
    """[{country, city, remote}], in the order written, without repeats."""
    found: List[dict] = []

    def add(country: str, city: str, remote: bool) -> dict:
        p = {"country": country, "city": city, "remote": remote}
        found.append(p)
        return p

    for segment in re.split(r"[;|/\n]", text or ""):
        remote = bool(_REMOTE.search(segment))
        segment = _REMOTE.sub(", ", segment)
        last: Optional[dict] = None      # the city the next word may qualify
        settled = False                  # and whether one already has
        near = ""                        # the country the words are in
        pending = ""                     # a word that may turn out to be one
        for tok in _tokens(segment):
            key = _fold(tok)
            region = _REGION.get(key) or _REGION_CODE.get(tok)
            country = _COUNTRY.get(key) or _CODE.get(tok)
            if tok in _REGION_CODE and tok in _CODE:
                # "CA" is California after a US or unknown city, else Canada.
                here = last["country"] if last else near
                if here:
                    region, country = ((region, None) if here == region
                                       else (None, country))
                elif pending:
                    country = None
                else:
                    region = None
            if key in _CITY and not (region and last):
                name, home = _CITY[key]
                if key in _COUNTRY and last:             # "..., Singapore"
                    if last["country"] == home:
                        continue
                last, pending = add(home, name, remote), ""
                settled, near = False, home
                continue
            where = region or country
            if where:
                near = where
                if pending:
                    last, pending, settled = add(where, pending, remote), "", True
                elif last and last["country"] == where:
                    settled = True
                elif last and last["city"] in _SHARED and not settled:
                    last["country"], settled = where, True
                else:
                    add(where, "", remote)
                    last = None
                continue
            last = None
            pending = tok if re.fullmatch(r"[^\W\d_][^\d_]{2,}", tok) else ""

    out: List[dict] = []
    for p in found:
        if p in out:
            continue
        # "Canada - Toronto" is one place, not Canada and also Toronto.
        if not p["city"] and any(o["country"] == p["country"] and o["city"]
                                 and (o["remote"] or not p["remote"]) for o in found):
            continue
        out.append(p)
    return out

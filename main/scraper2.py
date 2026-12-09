import json
import os
import sys
import time
from pathlib import Path

import requests

TITLE_KEYWORDS = {
    "software engineer",
    "senior software engineer",
    "backend engineer",
    "python developer",
    "software developer",
    "application developer",
    "full-stack",
    "data engineer",
    "data scientist",
    "machine learning engineer",
    "machine learning",
    "artificial intelligence",
    "ai/ml",
    "devops",
    "site reliability",
    "cloud engineer",
    "qa automation",
    "sales engineer",
    "engineer",
    "full stack",
}

DESCRIPTION_KEYWORDS = {
    "python",
    "machine learning",
    "artificial intelligence",
    "ai/ml",
    "backend",
    "full-stack",
    "full stack",
    "data engineering",
    "software engineering",
    "software development",
    "devops",
    "site reliability",
    "cloud engineering",
    "qa automation",
}

LOCATION_KEYWORDS = {
    "fort worth",
    "ft. worth",
    "ft worth",
    "dallas-fort worth",
    "dallas fort worth",
    "dfw",
    "arlington",
    "addison",
    "allen",
    "balch springs",
    "bedford",
    "burleson",
    "carrollton",
    "cedar hill",
    "colleyville",
    "coppell",
    "dallas",
    "desoto",
    "denton",
    "duncanville",
    "euless",
    "farmers branch",
    "flower mound",
    "frisco",
    "garland",
    "grand prairie",
    "grapevine",
    "haltom city",
    "highland park",
    "hurst",
    "irving",
    "keller",
    "lewisville",
    "mansfield",
    "mckinney",
    "mesquite",
    "north richland hills",
    "plano",
    "richardson",
    "roanoke",
    "rockwall",
    "rowlett",
    "southlake",
    "the colony",
    "wylie",
}

REQUEST_INTERVAL_SECONDS = 2
REMOTIVE_CACHE_SECONDS = 6 * 60 * 60
REMOTIVE_CACHE_PATH = (
    Path.home() / ".job-hunt-scraper" / "remotive-cache.json"
)
_last_request_time = 0


def request_json(url, params=None, headers=None):
    global _last_request_time

    delay = REQUEST_INTERVAL_SECONDS - (time.monotonic() - _last_request_time)
    if delay > 0:
        time.sleep(delay)

    _last_request_time = time.monotonic()
    response = requests.get(
        url,
        params=params,
        headers=headers,
        timeout=30,
    )
    response.raise_for_status()
    return response.json()


def normalize_job(
    source,
    company,
    title,
    location,
    description,
    apply_url,
    is_remote=False,
):
    return {
        "source": str(source or ""),
        "company": str(company or ""),
        "title": str(title or ""),
        "location": str(location or ""),
        "description": description or "",
        "apply_url": str(apply_url or ""),
        "is_remote": is_remote,
    }


# -------------------------
# GREENHOUSE
# -------------------------

def fetch_greenhouse(board_token):
    url = f"https://boards-api.greenhouse.io/v1/boards/{board_token}/jobs"

    jobs = []

    for job in request_json(url, params={"content": "true"}).get("jobs", []):
        jobs.append(
            normalize_job(
                source="greenhouse",
                company=board_token,
                title=job["title"],
                location=job.get("location", {}).get("name", ""),
                description=job.get("content", ""),
                apply_url=job["absolute_url"],
            )
        )

    return jobs


def fetch_smartrecruiters(company_identifier):
    data = request_json(
        f"https://api.smartrecruiters.com/v1/companies/"
        f"{company_identifier}/postings",
        params={
            "destination": "PUBLIC",
            "limit": 100,
            "offset": 0,
        },
    )

    jobs = []
    for posting in data.get("content", []):
        location_data = posting.get("location") or {}
        location = ", ".join(
            value
            for value in (
                location_data.get("city", ""),
                location_data.get("region", ""),
                location_data.get("country", ""),
            )
            if value
        )
        posting_id = posting.get("id", "")
        jobs.append(
            normalize_job(
                source="smartrecruiters",
                company=company_identifier,
                title=posting.get("name", ""),
                location=location,
                description="",
                apply_url=(
                    f"https://jobs.smartrecruiters.com/"
                    f"{company_identifier}/{posting_id}"
                ),
                is_remote=location_data.get("remote", False),
            )
        )
    return jobs


def save_remotive_cache(cache):
    try:
        REMOTIVE_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        REMOTIVE_CACHE_PATH.write_text(
            json.dumps(cache),
            encoding="utf-8",
        )
    except OSError as error:
        raise RuntimeError(
            f"Could not save Remotive cache: {error}"
        ) from error


def read_remotive_cache():
    try:
        cache = json.loads(
            REMOTIVE_CACHE_PATH.read_text(encoding="utf-8")
        )
    except FileNotFoundError:
        return None
    except (OSError, json.JSONDecodeError) as error:
        raise RuntimeError(
            f"Could not read Remotive cache: {error}"
        ) from error

    age = time.time() - cache.get("requested_at", 0)
    if age >= REMOTIVE_CACHE_SECONDS:
        return None

    if cache.get("error"):
        print(
            "Remotive request is being held until its 6-hour "
            f"cooldown expires: {cache['error']}"
        )
        return []

    return cache.get("jobs", [])


def fetch_remotive():
    cached_jobs = read_remotive_cache()
    if cached_jobs is not None:
        return cached_jobs

    request_time = time.time()
    cache = {
        "requested_at": request_time,
        "jobs": [],
        "error": "The previous request did not complete.",
    }
    save_remotive_cache(cache)

    try:
        data = request_json("https://remotive.com/api/remote-jobs")
    except requests.RequestException as error:
        cache["error"] = str(error)
        save_remotive_cache(cache)
        raise

    jobs = [
        normalize_job(
            source="remotive",
            company=posting.get("company_name", ""),
            title=posting.get("title", ""),
            location=(
                "Remote - "
                + posting.get("candidate_required_location", "Worldwide")
            ),
            description=posting.get("description", ""),
            apply_url=posting.get("url", ""),
            is_remote=True,
        )
        for posting in data.get("jobs", [])
    ]

    cache["jobs"] = jobs
    cache["error"] = ""
    save_remotive_cache(cache)
    return jobs


# -------------------------
# LEVER
# -------------------------

def fetch_lever(company):
    url = (
        f"https://api.lever.co/v0/postings/"
        f"{company}?mode=json"
    )

    jobs = []

    for posting in request_json(url):
        jobs.append(
            normalize_job(
                source="lever",
                company=company,
                title=posting["text"],
                location=posting.get("categories", {}).get("location", ""),
                description=posting.get(
                    "descriptionPlain",
                    ""
                ),
                apply_url=posting["hostedUrl"],
            )
        )

    return jobs


# -------------------------
# ASHBY
# -------------------------

def fetch_ashby(org):
    data = request_json(
        f"https://api.ashbyhq.com/posting-api/job-board/{org}",
        params={"includeCompensation": "false"},
    )
    return [
        normalize_job(
            source="ashby",
            company=org,
            title=posting.get("title", ""),
            location=posting.get("location", ""),
            description=posting.get("descriptionPlain", ""),
            apply_url=posting.get("applyUrl") or posting.get("jobUrl", ""),
            is_remote=posting.get("isRemote", False),
        )
        for posting in data.get("jobs", [])
    ]


def fetch_adzuna():
    app_id = os.getenv("ADZUNA_APP_ID")
    app_key = os.getenv("ADZUNA_APP_KEY")
    if not app_id or not app_key:
        print("Skipping Adzuna: set ADZUNA_APP_ID and ADZUNA_APP_KEY.")
        return []

    data = request_json(
        "https://api.adzuna.com/v1/api/jobs/us/search/1",
        params={
            "app_id": app_id,
            "app_key": app_key,
            "where": "Fort Worth, Texas",
            "distance": 40,
            "results_per_page": 50,
        },
    )
    return [
        normalize_job(
            source="adzuna",
            company=posting.get("company", {}).get("display_name", "Adzuna"),
            title=posting.get("title", ""),
            location=posting.get("location", {}).get("display_name", ""),
            description=posting.get("description", ""),
            apply_url=posting.get("redirect_url", ""),
        )
        for posting in data.get("results", [])
    ]


def fetch_usajobs():
    api_key = os.getenv("USAJOBS_API_KEY")
    user_agent = os.getenv("USAJOBS_USER_AGENT")
    if not api_key or not user_agent:
        print(
            "Skipping USAJOBS: set USAJOBS_API_KEY and "
            "USAJOBS_USER_AGENT (your email address)."
        )
        return []

    data = request_json(
        "https://data.usajobs.gov/api/search",
        params={
            "LocationName": "Fort Worth, Texas",
            "Radius": 40,
            "ResultsPerPage": 100,
            "Page": 1,
        },
        headers={
            "Host": "data.usajobs.gov",
            "User-Agent": user_agent,
            "Authorization-Key": api_key,
        },
    )

    items = data.get("SearchResult", {}).get("SearchResultItems", [])
    jobs = []
    for item in items:
        posting = item.get("MatchedObjectDescriptor", {})
        locations = posting.get("PositionLocation", [])
        location = ", ".join(
            entry.get("LocationName", "")
            for entry in locations
            if entry.get("LocationName")
        )
        jobs.append(
            normalize_job(
                source="usajobs",
                company=posting.get("OrganizationName", "U.S. Government"),
                title=posting.get("PositionTitle", ""),
                location=location,
                description=posting.get("UserArea", {}).get(
                    "Details", {}
                ).get("JobSummary", ""),
                apply_url=posting.get("PositionURI", ""),
            )
        )
    return jobs


def fetch_jobicy():
    data = request_json(
        "https://jobicy.com/api/jobs",
        params={
            "count": 100,
            "geo": "usa",
        },
    )
    return [
        normalize_job(
            source="jobicy",
            company=posting.get("companyName", ""),
            title=posting.get("jobTitle", ""),
            location=f"Remote - {posting.get('jobGeo') or 'USA'}",
            description=posting.get("jobDescription", ""),
            apply_url=posting.get("url", ""),
            is_remote=True,
        )
        for posting in data.get("jobs", [])
    ]


# -------------------------
# FILTERING
# -------------------------

def matches_job(job):
    title = job["title"].lower()
    description = job["description"].lower()

    return any(
        keyword in title
        for keyword in TITLE_KEYWORDS
    ) or any(
        keyword in description
        for keyword in DESCRIPTION_KEYWORDS
    )


def matches_location(job):
    location = job["location"].lower()

    if any(
        keyword in location
        for keyword in LOCATION_KEYWORDS
    ):
        return True

    return job.get("is_remote", False) and any(
        region in location
        for region in (
            "worldwide",
            "anywhere",
            "united states",
            "usa",
            "north america",
        )
    )


# -------------------------
# CONFIGURATION
# -------------------------

GREENHOUSE_BOARDS = [
    "stripe",
    "airbnb",
]

LEVER_COMPANIES = [
    "netflix",
    "palantir",
]

ASHBY_ORGS = [
    "openai",
]

SMARTRECRUITERS_COMPANIES = []
RESULTS_FILE = Path(__file__).resolve().parent.parent / "results.txt"

# -------------------------
# MAIN
# -------------------------

def add_source_jobs(jobs, label, fetcher, *args):
    try:
        source_jobs = fetcher(*args)
    except (
        requests.RequestException,
        RuntimeError,
        ValueError,
        KeyError,
        TypeError,
    ) as error:
        print(f"{label} failed: {error}")
        return

    jobs.extend(source_jobs)
    print(f"{label}: {len(source_jobs)} postings retrieved")


def load_all_jobs():
    jobs = []

    for board in GREENHOUSE_BOARDS:
        add_source_jobs(
            jobs,
            f"Greenhouse ({board})",
            fetch_greenhouse,
            board,
        )

    for company in LEVER_COMPANIES:
        add_source_jobs(
            jobs,
            f"Lever ({company})",
            fetch_lever,
            company,
        )

    for org in ASHBY_ORGS:
        add_source_jobs(
            jobs,
            f"Ashby ({org})",
            fetch_ashby,
            org,
        )

    for company in SMARTRECRUITERS_COMPANIES:
        add_source_jobs(
            jobs,
            f"SmartRecruiters ({company})",
            fetch_smartrecruiters,
            company,
        )

    add_source_jobs(jobs, "Adzuna", fetch_adzuna)
    add_source_jobs(jobs, "USAJOBS", fetch_usajobs)
    add_source_jobs(jobs, "Jobicy", fetch_jobicy)
    add_source_jobs(jobs, "Remotive", fetch_remotive)
    return jobs


def main():
    all_jobs = load_all_jobs()
    matching_jobs = [
        job
        for job in all_jobs
        # Re-enable this condition to filter by job title and description.
        # if matches_job(job)
        if matches_location(job)
    ]

    try:
        with RESULTS_FILE.open("w", encoding="utf-8") as result_file:
            result_file.write(
                f"Found {len(matching_jobs)} jobs in the target locations\n\n"
            )
            for job in matching_jobs:
                result_file.write(
                    f"[{job['source']}] "
                    f"{job['company']} | "
                    f"{job['title']} | "
                    f"{job['location']}\n"
                )
                result_file.write(f"{job['apply_url']}\n")
                result_file.write("-" * 80 + "\n")
    except OSError as error:
        print(
            f"Could not write results file '{RESULTS_FILE}': {error}",
            file=sys.stderr,
        )
        return 1

    print(f"Saved {len(matching_jobs)} jobs to {RESULTS_FILE}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
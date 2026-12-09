# Job-Hunt-Web-Scraper
Personal project to find jobs

## Run the search

Run the scraper manually from the project directory. It makes one pass over the configured sources and exits; it does not schedule or continuously run:

```powershell
python -m pip install -r requirements.txt
python main\scraper2.py
```

The script filters results to Fort Worth and DFW locations. Broadly eligible remote postings are also included. It writes every matching job returned by configured sources to `results.txt` in the project root, replacing the file on each run.

## Job sources

The scraper supports Greenhouse, Lever, Ashby, SmartRecruiters, Adzuna, USAJOBS, Jobicy, and Remotive. Company-hosted ATS sources need their public board identifiers configured in `main\scraper2.py`. Add SmartRecruiters company identifiers to `SMARTRECRUITERS_COMPANIES`; that list is empty by default. Jobicy's public Jobs API is queried for USA-eligible remote listings and does not require an API key. Keep Jobicy attribution and its listing URL in results.

Adzuna and USAJOBS require credentials supplied through environment variables, not source code:

```powershell
$env:ADZUNA_APP_ID = "your-app-id"
$env:ADZUNA_APP_KEY = "your-app-key"
$env:USAJOBS_API_KEY = "your-usajobs-api-key"
$env:USAJOBS_USER_AGENT = "you@example.com"
```

The script makes requests sequentially, with at least two seconds between requests. Remotive results are cached for six hours to honor its request guidance. The cache is stored at `~\.job-hunt-scraper\remotive-cache.json` on Windows. Remotive listings should retain their source attribution and application links.

## LinkedIn URL search

Run `python main\linkedin_scraper.py` from the project directory and enter a job title. It searches up to the first three result pages for the Dallas-Fort Worth Metroplex, excludes results whose listed location includes Dallas, and writes the remaining job URLs separated by blank lines to `linkedin.txt` in the current working directory.
Requests are spaced at least one second apart, including redirects. If LinkedIn responds with HTTP 429, the scraper waits for the `Retry-After` delay before its next request (or 60 seconds when none is provided).

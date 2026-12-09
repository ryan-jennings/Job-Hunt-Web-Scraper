import argparse
import html
import json
import sys
from html.parser import HTMLParser
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import Request, urlopen


class _HTMLTextExtractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_data(self, data):
        text = data.strip()
        if text:
            self.parts.append(text)

    def handle_starttag(self, tag, attrs):
        if tag in ("br", "p", "li"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("p", "li"):
            self.parts.append("\n")

    def text(self):
        result = " ".join("".join(self.parts).split())
        return html.unescape(result)


class _PageParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.json_ld_parts = []
        self.capture_json_ld = False
        self.description_depth = 0
        self.description_parts = []
        self.description_depth_target = None

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)

        if tag == "script" and attributes.get("type", "").lower() == "application/ld+json":
            self.capture_json_ld = True
            self.json_ld_parts = []
            return

        if self.description_depth == 0:
            marker = " ".join(
                (
                    attributes.get("id", ""),
                    attributes.get("class", ""),
                )
            ).lower()
            if any(name in marker for name in (
                "job-description",
                "description__text",
                "show-more-less-html",
                "job-details",
            )):
                self.description_depth_target = tag
                self.description_depth = 1
                return

        if self.description_depth > 0:
            self.description_depth += 1
            if tag in ("br", "p", "li"):
                self.description_parts.append("\n")

    def handle_data(self, data):
        if self.capture_json_ld:
            self.json_ld_parts.append(data)
        elif self.description_depth > 0:
            text = data.strip()
            if text:
                self.description_parts.append(text)

    def handle_endtag(self, tag):
        if self.capture_json_ld and tag == "script":
            self.capture_json_ld = False

        if self.description_depth > 0:
            if tag in ("p", "li"):
                self.description_parts.append("\n")
            self.description_depth -= 1
            if self.description_depth == 0:
                self.description_depth_target = None

    def description_from_html(self):
        text = " ".join("".join(self.description_parts).split())
        return html.unescape(text)


def html_to_text(value):
    parser = _HTMLTextExtractor()
    parser.feed(value)
    return parser.text()


def _find_job_postings(value):
    if isinstance(value, dict):
        if value.get("@type") == "JobPosting" or "description" in value:
            yield value
        for child in value.values():
            yield from _find_job_postings(child)
    elif isinstance(value, list):
        for child in value:
            yield from _find_job_postings(child)


def extract_description(html_content):
    parser = _PageParser()
    parser.feed(html_content)

    script_text = "".join(parser.json_ld_parts)
    if script_text:
        try:
            data = json.loads(script_text)
            for posting in _find_job_postings(data):
                description = posting.get("description")
                if description:
                    text = html_to_text(description)
                    if text:
                        return text
        except json.JSONDecodeError:
            pass

    return parser.description_from_html()


def is_public_linkedin_job_url(url):
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        return False

    hostname = (parsed.hostname or "").lower()
    if hostname not in ("linkedin.com", "www.linkedin.com"):
        return False

    # Restricting the request to public job pages avoids login flows and stored credentials.
    return parsed.path.startswith("/jobs/view/")


def _http_error_message(error):
    if error.code == 429:
        retry_after = error.headers.get("Retry-After") if error.headers else None
        if retry_after:
            return (
                "LinkedIn rate-limited this request (HTTP 429). "
                f"Wait at least {retry_after} before trying again."
            )
        return (
            "LinkedIn rate-limited this request (HTTP 429). "
            "Wait before trying again; repeated requests may extend the limit."
        )

    return f"LinkedIn returned HTTP {error.code}"


def fetch_job_description(url):
    if not is_public_linkedin_job_url(url):
        raise ValueError("Enter a public LinkedIn job URL such as https://www.linkedin.com/jobs/view/123456")

    request = Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0",
            "Accept": "text/html",
            "Accept-Language": "en-US,en;q=0.9",
        },
    )

    try:
        with urlopen(request, timeout=20) as response:
            html_content = response.read().decode("utf-8", errors="replace")
    except HTTPError as error:
        raise RuntimeError(_http_error_message(error)) from error
    except URLError as error:
        raise RuntimeError(f"Could not reach LinkedIn: {error.reason}") from error

    description = extract_description(html_content)
    if not description:
        raise RuntimeError("No public job description was found on that page")

    return description


def _search_page_urls(keywords, location, limit):
    query = urlencode({
        "keywords": " ".join(keywords),
        "location": location,
        "start": 0,
    })
    request = Request(
        f"https://www.linkedin.com/jobs/search/?{query}",
        headers={
            "User-Agent": "Mozilla/5.0",
            "Accept": "text/html",
            "Accept-Language": "en-US,en;q=0.9",
        },
    )

    try:
        with urlopen(request, timeout=20) as response:
            html_content = response.read().decode("utf-8", errors="replace")
    except HTTPError as error:
        raise RuntimeError(_http_error_message(error)) from error
    except URLError as error:
        raise RuntimeError(f"Could not reach LinkedIn: {error.reason}") from error

    job_ids = []
    class JobLinkParser(HTMLParser):
        def handle_starttag(self, tag, attrs):
            if tag != "a":
                return

            for name, value in attrs:
                if name != "href" or not value:
                    continue
                parsed = urlparse(html.unescape(value))
                if not parsed.path.startswith("/jobs/view/"):
                    continue
                job_id = parsed.path.rstrip("/").split("/")[-1]
                if job_id and job_id not in job_ids:
                    job_ids.append(job_id)

    JobLinkParser().feed(html_content)
    return [
        f"https://www.linkedin.com/jobs/view/{job_id}"
        for job_id in job_ids[:limit]
    ]


def search_job_descriptions(keywords, limit=20):
    fort_worth_urls = _search_page_urls(
        keywords,
        "Fort Worth, Texas",
        20,
    )

    if len(fort_worth_urls) >= 20:
        urls = fort_worth_urls
    else:
        urls = _search_page_urls(
            keywords,
            "Dallas-Fort Worth Metroplex",
            20,
        )

    for url in urls[:limit]:
        yield url, fetch_job_description(url)


def main():
    argument_parser = argparse.ArgumentParser(
        description="Search public LinkedIn jobs or print one public job description.",
    )
    argument_parser.add_argument("url", nargs="?", help="Public LinkedIn job URL")
    argument_parser.add_argument(
        "--keywords",
        nargs="+",
        help="Words used to narrow the Fort Worth job search",
    )
    argument_parser.add_argument(
        "--limit",
        type=int,
        default=20,
        help="Maximum number of jobs to print (default: 20)",
    )
    arguments = argument_parser.parse_args()

    if arguments.limit < 1:
        argument_parser.error("--limit must be at least 1")

    try:
        if arguments.keywords:
            if arguments.url:
                argument_parser.error("Use either a job URL or --keywords, not both")

            found = False
            for url, description in search_job_descriptions(
                arguments.keywords,
                arguments.limit,
            ):
                found = True
                print(f"\n{url}\n")
                print(description)

            if not found:
                print("No public jobs were found.", file=sys.stderr)
                return 1
        else:
            url = arguments.url or input("Public LinkedIn job URL: ").strip()
            print(fetch_job_description(url))
    except (ValueError, RuntimeError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
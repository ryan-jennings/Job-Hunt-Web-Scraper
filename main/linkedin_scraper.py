import requests
from bs4 import BeautifulSoup
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlencode, urljoin
import time


class JobScraper:
    def __init__(self):
        self.session = requests.Session()
        self.last_request_time = None
        self.request_interval_seconds = 1

    def get_url(self, url):
        for redirect_count in range(6):
            if self.last_request_time is not None:
                delay = self.request_interval_seconds - (
                    time.monotonic() - self.last_request_time
                )
                if delay > 0:
                    time.sleep(delay)

            try:
                response = self.session.get(
                    url,
                    timeout=10,
                    allow_redirects=False,
                )
            finally:
                self.last_request_time = time.monotonic()

            if response.status_code == 429:
                self.request_interval_seconds = self.retry_after_seconds(
                    response
                )
                response.raise_for_status()

            self.request_interval_seconds = 1

            if response.is_redirect:
                redirect_url = response.headers.get("Location")
                if not redirect_url:
                    raise requests.TooManyRedirects(
                        f"Redirect from {url} has no Location header."
                    )
                url = urljoin(response.url, redirect_url)
                continue

            response.raise_for_status()
            return response

        raise requests.TooManyRedirects(
            f"Too many redirects while requesting {url}."
        )

    @staticmethod
    def retry_after_seconds(response):
        retry_after = response.headers.get("Retry-After")
        if not retry_after:
            return 60

        try:
            return min(3600, max(1, float(retry_after)))
        except ValueError:
            try:
                retry_time = parsedate_to_datetime(retry_after)
                if retry_time.tzinfo is None:
                    retry_time = retry_time.replace(tzinfo=timezone.utc)
                seconds = (
                    retry_time - datetime.now(timezone.utc)
                ).total_seconds()
                return min(3600, max(1, seconds))
            except (TypeError, ValueError, OverflowError):
                return 60

    def build_search_url(self, base_url, job_title, page):
        query = urlencode({
            "keywords": job_title,
            "location": "Dallas-Fort Worth Metroplex",
            "start": (page - 1) * 25,
        })
        return f"{base_url}/jobs/search?{query}"

    def get_job_links(self, search_url):
        print(f"Searching: {search_url}")

        response = self.get_url(search_url)

        soup = BeautifulSoup(
            response.text,
            "html.parser"
        )

        links = []
        for link in soup.select('a[href*="/jobs/view/"]'):
            card = link.find_parent("li")
            if card is None:
                card = link.find_parent(class_="base-search-card")
            if card is None:
                card = link.find_parent(class_="base-card")

            location = ""
            if card is not None:
                location_element = card.select_one(
                    ".job-search-card__location"
                )
                if location_element is None:
                    location_element = card.select_one(
                        ".base-search-card__metadata"
                    )
                if location_element is not None:
                    location = location_element.get_text(
                        " ",
                        strip=True
                    )

            if "dallas" in location.casefold():
                continue

            href = link.get("href")
            if href:
                links.append(urljoin(response.url, href))

        return links

    def save_urls(self, urls, output_file):
        with open(output_file, "w", encoding="utf-8") as output:
            for url in urls:
                output.write(f"{url}\n\n")

        print(f"Saved {len(urls)} job URLs to {output_file}")


def main():

    job_title = input(
        "Enter job title to search: "
    )

    base_url = "https://www.linkedin.com"

    scraper = JobScraper()

    all_job_links = []

    MAX_PAGES = 3

    for page in range(1, MAX_PAGES + 1):

        search_url = scraper.build_search_url(
            base_url,
            job_title,
            page
        )

        try:
            links = scraper.get_job_links(
                search_url
            )

            if not links:
                break

            all_job_links.extend(links)

        except requests.RequestException as ex:
            print(
                f"Could not process page {page}"
            )
            print(ex)

    unique_links = list(
        dict.fromkeys(all_job_links)
    )

    print(
        f"Found {len(unique_links)} unique jobs"
    )

    scraper.save_urls(
        unique_links,
        "linkedin.txt"
    )


if __name__ == "__main__":
    main()
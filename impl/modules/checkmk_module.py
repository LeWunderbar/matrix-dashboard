import threading
from urllib.parse import urljoin, urlsplit

import requests


LOCATIONS = ("cloud", "prem", "colo")
COUNT_COLUMNS = ("all",) + LOCATIONS
SERVICE_STATES = (2, 1, 0)
STATE_NAMES = {"OK": 0, "WARN": 1, "WARNING": 1, "CRIT": 2, "CRITICAL": 2, "UNKNOWN": 3}
SERVICE_COLUMNS = (
    "host_name",
    "state",
    "acknowledged",
    "scheduled_downtime_depth",
    "host_labels",
)


def empty_counts():
    return {state: {column: 0 for column in COUNT_COLUMNS} for state in SERVICE_STATES}


def _extensions(item):
    extensions = item.get("extensions", {})
    return extensions if isinstance(extensions, dict) else {}


def _records(payload):
    if not isinstance(payload, dict):
        raise ValueError("Checkmk API returned an unexpected collection.")
    records = payload.get("value", payload.get("members"))
    if not isinstance(records, list):
        raise ValueError("Checkmk API response did not contain a collection.")
    return records


def _next_page(payload, response):
    links = payload.get("_links", payload.get("links", []))
    if isinstance(links, dict):
        links = [dict(link, rel=rel) for rel, link in links.items() if isinstance(link, dict)]
    if isinstance(links, list):
        for link in links:
            if not isinstance(link, dict):
                continue
            relation = str(link.get("rel", "")).lower()
            if relation == "next" or relation.endswith("/next"):
                return link.get("href") or link.get("url")
    next_link = response.links.get("next", {})
    return next_link.get("url")


def _location_from_label(label):
    if not isinstance(label, str):
        return None
    key, separator, value = label.strip().partition(":")
    if separator and key.rsplit("/", 1)[-1].strip().lower() == "location":
        location = value.strip().lower()
        if location in LOCATIONS:
            return location
    return None


def _label_location(labels):
    if isinstance(labels, str):
        return _location_from_label(labels)

    if isinstance(labels, dict):
        for name, value in labels.items():
            location = _location_from_label(str(name))
            if location is not None:
                return location

            if str(name).split("/")[-1].strip().lower() == "location":
                location = _location_from_label(value)
                if location is None:
                    location = str(value).strip().lower()
                if location in LOCATIONS:
                    return location
            location = _location_from_label(value)
            if location is not None:
                return location
        return None

    if isinstance(labels, (list, tuple)):
        for label in labels:
            if isinstance(label, str):
                location = _location_from_label(label)
                if location is not None:
                    return location
            elif isinstance(label, dict):
                location = _label_location(label)
                if location is not None:
                    return location
                name = label.get("id", label.get("name", label.get("key")))
                value = label.get("value")
                location = _location_from_label(name)
                if location is not None:
                    return location
                if str(name).split("/")[-1].strip().lower() == "location":
                    location = _location_from_label(value)
                    if location is None:
                        location = str(value).strip().lower()
                    if location in LOCATIONS:
                        return location
    return None


def _host_location(record):
    extensions = _extensions(record)
    attributes = extensions.get("attributes", {})
    effective_attributes = extensions.get("effective_attributes", {})

    location = _label_location(extensions.get("host_labels", extensions.get("labels")))
    if location is not None:
        return location
    if isinstance(effective_attributes, dict):
        location = _label_location(effective_attributes.get("labels"))
        if location is not None:
            return location
    if isinstance(attributes, dict):
        return _label_location(attributes.get("labels"))
    return None


def _service_state(value):
    if isinstance(value, str):
        name = value.upper()
        if name in STATE_NAMES:
            return STATE_NAMES[name]
        try:
            return int(value)
        except ValueError:
            return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _as_bool(value):
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


def _service_location(service, host_locations):
    extensions = _extensions(service)
    direct_labels = extensions.get("host_labels", service.get("host_labels"))
    location = _label_location(direct_labels)
    if location is not None:
        return location
    host_name = extensions.get("host_name", service.get("host_name"))
    return host_locations.get(host_name)


def aggregate_service_counts(host_records, service_records):
    host_locations = {}
    for host in host_records:
        extensions = _extensions(host)
        host_name = host.get("id") or extensions.get("host_name") or extensions.get("name")
        location = _host_location(host)
        if host_name and location:
            host_locations[host_name] = location

    counts = empty_counts()
    for service in service_records:
        extensions = _extensions(service)
        state = _service_state(extensions.get("state", service.get("state")))
        if state not in counts:
            continue

        if state != 0:
            acknowledged = extensions.get("acknowledged", service.get("acknowledged"))
            downtime = extensions.get(
                "downtime",
                extensions.get("scheduled_downtime_depth", service.get("downtime", False)),
            )
            if _as_bool(acknowledged) or _as_bool(downtime):
                continue

        counts[state]["all"] += 1
        location = _service_location(service, host_locations)
        if location is not None:
            counts[state][location] += 1
    return counts


class CheckmkModule:
    def __init__(self, config):
        self._lock = threading.Lock()
        self._counts = empty_counts()
        self._error = "Checkmk is not configured"
        self._stop_event = threading.Event()

        self._site_url = config.get("CheckMK", "site_url", fallback="").strip().rstrip("/")
        self._username = config.get("CheckMK", "username", fallback="").strip()
        self._secret = config.get("CheckMK", "automation_secret", fallback="").strip()
        self._verify_ssl = config.getboolean("CheckMK", "verify_ssl", fallback=True)
        self._refresh_interval = max(10, config.getint("CheckMK", "refresh_interval", fallback=60))

        if not (self._site_url and self._username and self._secret):
            return

        self._api_url = self._site_url + "/check_mk/api/1.0/"
        self._headers = {
            "Authorization": f"Bearer {self._username} {self._secret}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
        threading.Thread(target=self._poll, name="checkmk-poller", daemon=True).start()

    def get_snapshot(self):
        with self._lock:
            counts = {state: values.copy() for state, values in self._counts.items()}
            return counts, self._error

    def _get_collection(self, path, params=None):
        url = urljoin(self._api_url, path)
        api_origin = urlsplit(self._api_url)
        records = []
        seen_urls = set()

        while url:
            if url in seen_urls:
                raise ValueError("Checkmk API returned a repeated pagination link.")
            seen_urls.add(url)

            response = requests.get(
                url,
                headers=self._headers,
                params=params if url == urljoin(self._api_url, path) else None,
                timeout=10,
                verify=self._verify_ssl,
            )
            self._raise_for_status(response)
            payload = response.json()
            records.extend(_records(payload))
            next_url = _next_page(payload, response)
            if not next_url:
                break

            next_url = urljoin(url, next_url)
            next_origin = urlsplit(next_url)
            if (next_origin.scheme, next_origin.netloc) != (api_origin.scheme, api_origin.netloc):
                raise ValueError("Checkmk API returned a pagination link outside its site.")
            url = next_url
        return records

    def _fetch_counts(self):
        hosts = self._get_collection(
            "domain-types/host_config/collections/all",
            params={"effective_attributes": True},
        )
        services = self._get_service_collection()
        return aggregate_service_counts(hosts, services)

    def _get_service_collection(self):
        response = requests.post(
            urljoin(self._api_url, "domain-types/service/collections/all"),
            headers=self._headers,
            json={"columns": list(SERVICE_COLUMNS)},
            timeout=10,
            verify=self._verify_ssl,
        )
        if response.status_code in (404, 405):
            return self._get_collection("domain-types/service/collections/all")
        self._raise_for_status(response)
        return _records(response.json())

    @staticmethod
    def _raise_for_status(response):
        try:
            response.raise_for_status()
        except requests.HTTPError as error:
            body = response.text.strip()
            if body:
                raise requests.HTTPError(
                    f"{error}; Checkmk response: {body}",
                    response=response,
                    request=response.request,
                ) from error
            raise

    def _poll(self):
        while not self._stop_event.is_set():
            try:
                counts = self._fetch_counts()
            except (requests.RequestException, ValueError) as error:
                message = str(error) or error.__class__.__name__
                print("[CheckMK] Update failed: " + message)
                with self._lock:
                    self._error = message
            else:
                with self._lock:
                    self._counts = counts
                    self._error = None
            self._stop_event.wait(self._refresh_interval)

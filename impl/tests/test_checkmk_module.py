import configparser
import unittest
from unittest.mock import Mock, patch

from modules.checkmk_module import (
    SERVICE_COLUMNS,
    CheckmkModule,
    aggregate_service_counts,
    empty_counts,
)


class CheckmkAggregationTests(unittest.TestCase):
    def test_counts_only_unhandled_problems_and_groups_by_host_location(self):
        hosts = [
            {"id": "prem-host", "extensions": {"attributes": {"labels": {"location": "prem"}}}},
            {"id": "cloud-host", "extensions": {"labels": ["location:cloud"]}},
        ]
        services = [
            {"extensions": {"host_name": "prem-host", "state": 1, "acknowledged": False, "downtime": False}},
            {"extensions": {"host_name": "prem-host", "state": 2, "acknowledged": True, "downtime": False}},
            {"extensions": {"host_name": "cloud-host", "state": 2, "acknowledged": False, "downtime": 1}},
            {"extensions": {"host_name": "cloud-host", "state": "OK", "acknowledged": True, "downtime": True}},
            {"extensions": {"host_name": "elsewhere", "state": 2, "acknowledged": False, "downtime": False}},
        ]

        counts = aggregate_service_counts(hosts, services)

        self.assertEqual(counts[1]["prem"], 1)
        self.assertEqual(counts[1]["all"], 1)
        self.assertEqual(counts[2]["prem"], 0)
        self.assertEqual(counts[2]["cloud"], 0)
        self.assertEqual(counts[2]["all"], 1)
        self.assertEqual(counts[0]["cloud"], 1)
        self.assertEqual(counts[0]["prem"], 0)
        self.assertEqual(counts[0]["all"], 1)

    def test_counts_services_using_inherited_effective_host_labels(self):
        hosts = [
            {
                "id": "colo-host",
                "extensions": {
                    "attributes": {"labels": {}},
                    "effective_attributes": {"labels": {"location": "colo"}},
                },
            }
        ]
        services = [
            {
                "extensions": {
                    "host_name": "colo-host",
                    "state": 2,
                    "acknowledged": 0,
                    "scheduled_downtime_depth": 0,
                }
            }
        ]

        counts = aggregate_service_counts(hosts, services)

        self.assertEqual(counts[2]["colo"], 1)
        self.assertEqual(counts[2]["all"], 1)

    def test_counts_services_when_label_is_encoded_as_location_value(self):
        hosts = [
            {
                "id": "prem-host",
                "extensions": {
                    "attributes": {"labels": {"location:prem": True}},
                },
            },
            {
                "id": "cloud-host",
                "extensions": {
                    "attributes": {"labels": ["location:cloud"]},
                },
            },
        ]
        services = [
            {"extensions": {"host_name": "prem-host", "state": 1}},
            {"extensions": {"host_name": "cloud-host", "state": 2}},
        ]

        counts = aggregate_service_counts(hosts, services)

        self.assertEqual(counts[1]["prem"], 1)
        self.assertEqual(counts[2]["cloud"], 1)
        self.assertEqual(counts[1]["all"], 1)
        self.assertEqual(counts[2]["all"], 1)

    def test_prefers_location_from_service_host_labels(self):
        services = [
            {
                "extensions": {
                    "host_name": "prem-host",
                    "host_labels": {"location": "prem"},
                    "state": 1,
                    "acknowledged": 0,
                    "scheduled_downtime_depth": 0,
                }
            }
        ]

        counts = aggregate_service_counts([], services)

        self.assertEqual(counts[1]["prem"], 1)
        self.assertEqual(counts[1]["all"], 1)

    def test_all_counts_services_without_a_location_label(self):
        services = [
            {"extensions": {"host_name": "unlabelled", "state": 1, "acknowledged": 0,
                            "scheduled_downtime_depth": 0}},
        ]

        counts = aggregate_service_counts([], services)

        self.assertEqual(counts[1]["all"], 1)
        self.assertEqual(counts[1]["cloud"], 0)
        self.assertEqual(counts[1]["prem"], 0)
        self.assertEqual(counts[1]["colo"], 0)

    def test_empty_counts_include_all_states_and_locations(self):
        self.assertEqual(
            empty_counts(),
            {
                2: {"all": 0, "cloud": 0, "prem": 0, "colo": 0},
                1: {"all": 0, "cloud": 0, "prem": 0, "colo": 0},
                0: {"all": 0, "cloud": 0, "prem": 0, "colo": 0},
            },
        )

    def test_requests_only_required_service_status_columns(self):
        config = configparser.ConfigParser()
        config["CheckMK"] = {
            "site_url": "https://checkmk.example.com/mysite",
            "username": "dashboard",
            "automation_secret": "secret",
        }
        response = Mock()
        response.status_code = 200
        response.json.return_value = {"value": []}

        with patch.object(CheckmkModule, "_poll"), patch(
            "modules.checkmk_module.requests.post", return_value=response
        ) as post:
            module = CheckmkModule(config)
            self.assertEqual(module._get_service_collection(), [])

        self.assertEqual(
            post.call_args.kwargs["json"],
            {"columns": list(SERVICE_COLUMNS)},
        )

    def test_falls_back_to_legacy_get_endpoint_when_post_is_unsupported(self):
        config = configparser.ConfigParser()
        config["CheckMK"] = {
            "site_url": "https://checkmk.example.com/mysite",
            "username": "dashboard",
            "automation_secret": "secret",
        }
        response = Mock()
        response.status_code = 405

        with patch.object(CheckmkModule, "_poll"), patch(
            "modules.checkmk_module.requests.post", return_value=response
        ), patch.object(CheckmkModule, "_get_collection", return_value=[]) as get_collection:
            module = CheckmkModule(config)
            self.assertEqual(module._get_service_collection(), [])

        get_collection.assert_called_once_with("domain-types/service/collections/all")

    def test_host_collection_requests_effective_labels_without_page_size(self):
        config = configparser.ConfigParser()
        config["CheckMK"] = {
            "site_url": "https://checkmk.example.com/mysite",
            "username": "dashboard",
            "automation_secret": "secret",
        }
        response = Mock()
        response.status_code = 200
        response.json.return_value = {"value": []}
        response.links = {}

        with patch.object(CheckmkModule, "_poll"), patch(
            "modules.checkmk_module.requests.get", return_value=response
        ) as get:
            module = CheckmkModule(config)
            self.assertEqual(
                module._get_collection(
                    "domain-types/host_config/collections/all",
                    params={"effective_attributes": True},
                ),
                [],
            )

        self.assertEqual(get.call_args.kwargs["params"], {"effective_attributes": True})

    def test_http_errors_include_checkmk_response_body(self):
        import requests

        response = Mock()
        response.raise_for_status.side_effect = requests.HTTPError("400 Client Error")
        response.text = '{"title":"Invalid parameter"}'
        response.request = Mock()

        with self.assertRaisesRegex(requests.HTTPError, "Invalid parameter"):
            CheckmkModule._raise_for_status(response)


if __name__ == "__main__":
    unittest.main()

from urllib.parse import urlencode, urlsplit

from django.core.management import BaseCommand
from django.core.management.base import CommandError
from django.test import RequestFactory
import requests

import settings
from apps.moneybird.exceptions import MoneybirdAPIException, TokensNotPresentException
from apps.moneybird.tools_moneybird import Moneybird


class Command(BaseCommand):
    help = 'Deletes all Products in Moneybird'

    def handle(self, *args, **options):
        site_url = urlsplit(settings.FULL_URL_PREFIX)
        request = RequestFactory().get(
            '/',
            secure=site_url.scheme == 'https',
            HTTP_HOST=site_url.netloc,
        )

        try:
            moneybird = Moneybird(request)
        except TokensNotPresentException as e:
            raise CommandError('Moneybird is not authenticated. Connect your Moneybird administration to the SBZ website before running this command.') from e
        except MoneybirdAPIException as e:
            raise CommandError('Failed to connect to Moneybird API: {}'.format(e.response.text)) from e

        administration_name = moneybird._get_administration()["name"]
        products = self.get_all_products(moneybird)
        self.stdout.write(
            'CAUTION: This will PERMANENTLY delete {} products from Moneybird administration {}.'.format(
                len(products), administration_name
            )
        )
        self.stdout.write("Type 'YES' to continue: ", ending='')
        if input().strip().lower() != 'yes':
            self.stdout.write('Deletion cancelled.')
            return

        for product in products:
            self.delete_product(moneybird, product["id"])
            print("Deleted: {}".format(product["title"]))


    def get_all_products(self, moneybird):
        page = 1
        per_page = 100
        products = []

        while True:
            query = urlencode({"page": page, "per_page": per_page})
            response = moneybird._get("{}/products?{}".format(moneybird.administration, query))
            page_products = response.json()
            products.extend(page_products)

            if len(page_products) < per_page:
                return products

            page += 1

    def delete_product(self, moneybird, product_id):
        response = requests.delete(Moneybird.BASE_URL + "{}/products/{}".format(moneybird.administration, product_id), headers={
            'Authorization': 'Bearer {}'.format(moneybird.access_token),
            'Accept': 'application/json',
        })
        return moneybird._response_handling(response)

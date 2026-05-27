from django.core.management import BaseCommand

from apps.grolsch.models import Product, UnresolvedPriceChange
from apps.grolsch.tools import DeKlok


class Command(BaseCommand):
    help = 'Updates prices of all Grolsch products'

    def handle(self, *args, **options):
        UnresolvedPriceChange.objects.all().delete()

        products = Product.objects.all()
        ids = list(products.values_list('grolsch_id', flat=True))

        klok = DeKlok()

        try:
            klok_products = klok.get_product_prices(ids)
        except ValueError:
            raise ValueError(f"Could not get product prices for ID: {ids}")

        unresolved_changes = []

        for klok_product in klok_products:
            id = klok_product["id"]
            product = products.filter(grolsch_id=id).first()
            price = int(round(100*klok_product["price"]["actual"]["amount"]))
            url = (DeKlok.KLOK_URL + klok_product["slug"]) if klok_product["slug"] else (DeKlok.KLOK_URL + "product/" + id)

            if product.grolsch_url != url:
                # Check if the URL is still correct
                product.grolsch_url = url
                product.save()

            if product.last_price != price and product.last_discount_price != price:
                # Check if the current (discount) price is still correct
                change = UnresolvedPriceChange()
                change.product = product
                change.new_price = price
                change.save()
                unresolved_changes.append(change)

            elif product.last_price == price:
                # If the current price is equal to the last known price, there is no discount
                product.last_discount_price = None
                product.save()

        return unresolved_changes

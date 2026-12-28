from datetime import datetime, timedelta, timezone

import requests
from django.shortcuts import redirect
from django.urls import reverse
from django.contrib import messages
from django.utils.safestring import mark_safe
from html import escape

import settings
from apps.moneybird.exceptions import *


class Moneybird:
    BASE_URL = "https://moneybird.com/api/v2/"
    OAUTH_URL = "https://moneybird.com/oauth/"
    EXPIRE_MARGIN = 5*60 # seconds

    def __init__(self, request, client_id=None, client_secret=None):
        from apps.moneybird.models import Settings
        self.request = request

        self.client_id = client_id or settings.mb_client_id
        self.client_secret = client_secret or settings.mb_client_secret
        
        self.access_token = Settings.get("access_token")
        self.refresh_token = Settings.get("refresh_token")
        self.auth_code = Settings.get("auth_code")
        self.created_at = Settings.get("token_created_at")
        self.expires_in = Settings.get("token_expires_in")

        # Currently, Moneybird API tokens do not expire, but if they change this in the future, and expires_in is added.
        if self.created_at and self.expires_in:
            self.access_token_expiry = datetime.fromtimestamp(float(self.created_at), tz=timezone.utc) + timedelta(seconds=int(self.expires_in)-Moneybird.EXPIRE_MARGIN)
        else:
            self.access_token_expiry = None

        self._auth()
        self.administration = self._get_administration()["id"]

    @staticmethod
    def instantiate_or_redirect(request, *args, **kwargs):
        # Function to instantiate a Moneybird instance or redirect to Moneybird OAuth page
        try:
            # Try to make an instance and authenticate
            return Moneybird(request, *args, **kwargs), None
        except TokensNotPresentException:
            # If all attempts at authenticating fail, redirect the user to request a new auth code
            return None, redirect(Moneybird.OAUTH_URL + "authorize?client_id={}&redirect_uri={}&response_type=code&scope={}".format(
                settings.mb_client_id, 
                request.build_absolute_uri(reverse('moneybird:code')),
                "sales_invoices settings",
            ))
        
        except MoneybirdAPIException as e:
            if isinstance(e, MoneybirdRateLimitExceededException):
                messages.error(request, "Rate limit exceeded, try again after {} seconds.".format(e.response.headers['RateLimit-Remaining']))
            else:
                messages.error(request, "An error occurred while connecting to the Moneybird API: {}".format(e.response.text))
                return None, redirect('moneybird:index')

    def _auth(self):
        # Function to authenticate with the Moneybird API

        # Moneybird Access Tokens currently do not expire, but they may add this in the future
        now = datetime.now(tz=timezone.utc)
        if not self.access_token_expiry:
            self.access_token_expiry = now + timedelta(days=365)

        try:
            if self.access_token and self.access_token_expiry > now:
                # Test if Access token is valid
                self._get("administrations")
            elif self.access_token and self.access_token_expiry <= now:
                # Request new Access token with Refresh token
                self._request_token("refresh_token", self.refresh_token, "refresh_token")
                # Test if new Access token is valid
                self._get("administrations")
            elif self.auth_code:
                # Request new Access token with Auth code
                self._request_token("code", self.auth_code, "authorization_code")
            else:
                raise TokensNotPresentException("Access token and auth code are not present.")
            
        except MoneybirdNotAuthenticatedException:
            # Remove Access token and try again
            self.access_token = None
            self._auth()
        except MoneybirdBadRequestException:
            # Remove Access token and raise TokensNotPresentException
            self.auth_code = None
            raise TokensNotPresentException("Tokens are not valid, request new auth code.")

    def _request_token(self, token_type, token, grant_type):
        # Function to request a token from the Moneybird API
        from apps.moneybird.models import Settings
        response = requests.post(Moneybird.OAUTH_URL + "token", data={
            token_type: token,
            "client_id": self.client_id,
            "client_secret": self.client_secret,
            "redirect_uri": self.request.build_absolute_uri(reverse('moneybird:code')),
            "grant_type": grant_type,
        })

        self._response_handling(response)

        data = response.json()
        self.refresh_token = data['refresh_token']
        self.access_token = data['access_token']
        self.created_at = data['created_at']
        self.access_token_expiry = None

        # Currently, Moneybird API tokens do not expire, but if they change this in the future, and expires_in is added.
        if 'expires_in' in data:
            self.expires_in = data['expires_in']
            self.access_token_expiry = datetime.now(tz=timezone.utc) + timedelta(seconds=int(data['expires_in'])-Moneybird.EXPIRE_MARGIN)
            Settings.set('token_expires_in', self.expires_in)

        Settings.set('refresh_token', self.refresh_token)
        Settings.set('access_token', self.access_token)
        Settings.set('token_created_at', self.created_at)

    def _get(self, method):
        response = requests.get(Moneybird.BASE_URL + method, headers={
            'Authorization': 'Bearer {}'.format(self.access_token),
            'Accept': 'application/json',
        })

        return self._response_handling(response)

    def _post(self, method, data):
        response = requests.post(Moneybird.BASE_URL + method, headers={
            'Authorization': 'Bearer {}'.format(self.access_token),
            'Accept': 'application/json',
        }, json=data)

        return self._response_handling(response)
    
    def _patch(self, method, data):
        response = requests.patch(Moneybird.BASE_URL + method, headers={
            'Authorization': 'Bearer {}'.format(self.access_token),
            'Accept': 'application/json',
        }, json=data)

        return self._response_handling(response)

    def _get_administration(self):
        # We expect the OAuth application to only have one active connection
        administrations = self._get("administrations").json()
        if len(administrations) > 1:
            return MoneybirdAdministrationException("More than one administration linked to OAuth application. This should be impossible.")
        elif len(administrations) < 1:
            return MoneybirdAdministrationException("No administration linked to OAuth application. This should be impossible.")
        return self._get("administrations").json()[0]
    
    @staticmethod
    def _response_handling(response):
        if response.status_code == 404:
            raise MoneybirdNotFoundException("Requested resource not found in Moneybird API", response=response)

        elif response.status_code == 402:
            raise MoneybirdAccountLimitReachedException("Moneybird account limit reached", response=response)
        
        elif response.status_code == 429:
            raise MoneybirdRateLimitExceededException("Moneybird API rate limit exceeded", response=response)
        
        elif response.status_code == 401:
            raise MoneybirdNotAuthenticatedException("Not authenticated to Moneybird API", response=response)

        elif response.status_code in [400, 403, 405, 406, 422]:
            # Bundling BadRequest, Forbidden, MethodNotAllowed, NotAcceptable and UnprocessableEntity together
            raise MoneybirdBadRequestException("Bad request to Moneybird API", response=response)
        
        elif response.status_code == 500:
            raise MoneybirdInternalServerErrorException("Moneybird API returned an internal server error", response=response)
        
        return response
    
    def create_missing_customers(self, request, orders):
        # Function to create missing customers in Moneybird when orders are sent
        from apps.moneybird.models import Customer

        for customer in Customer.objects.filter(pk__in=orders.values_list('customer_id', flat=True).distinct()):
            if customer.moneybird_id:
                try:
                    self.get_customer(customer.moneybird_id)
                    continue

                except MoneybirdNotFoundException:
                    customer.moneybird_id = ""
                    customer.save()
            
            response = self.create_customer(customer.as_moneybird_dict())
            customer.moneybird_id = response.json()['id']
            customer.save()
            messages.success(request, "Moneybird Customer does not exist yet. Customer {} created successfully in Moneybird.".format(customer.alexia_name))

    def create_missing_products(self, request, orders):
        # Function to create missing products in Moneybird when orders are sent
        from apps.moneybird.models import Product
        
        for product in Product.objects.filter(pk__in=orders.values_list('conceptorderdrink__conceptorderdrinkline__product', flat=True).distinct()):
            if product.moneybird_id:
                try:
                    response = self.get_product(product.moneybird_id)
                    moneybird_product = response.json()
                    if moneybird_product['title'] != product.alexia_name:
                        messages.warning(request, mark_safe("Product {} has a different name in Moneybird ({}). <a href='https://moneybird.com/{}/products/{}'>Consider updating it.</a>".format(escape(product.alexia_name), escape(moneybird_product['title']), escape(self.administration), escape(product.moneybird_id))))
                
                except MoneybirdNotFoundException:        
                    messages.error(request, "Moneybird Product does not exist. Removing Moneybird ID for product {}.".format(product.alexia_name))
                    product.moneybird_id = ""
                    product.save()
        
            if not product.moneybird_id:
                # Add product to MB with price 0
                moneybird_product_id = self.create_missing_product(product, 0)
                messages.error(request, mark_safe("Moneybird Product does not exist for {}. It has been added with price €0,00. <a href='https://moneybird.com/{}/products/{}'>Add the price to the Moneybird Product.</a>".format(escape(product.alexia_name), escape(self.administration), escape(moneybird_product_id))))

    def create_missing_product(self, product, price):
        response = self.create_product(product.as_moneybird_dict(price))
        product.moneybird_id = response.json()['id']
        product.save()
        return product.moneybird_id

    def create_invoice(self, order):
        return self._post("{}/sales_invoices".format(self.administration), {'sales_invoice': order.as_dict()})
    
    def get_product(self, product_id):
        return self._get("{}/products/{}".format(self.administration, product_id))
    
    def create_product(self, product):
        return self._post("{}/products".format(self.administration), {'product': product})

    def update_product(self, product_id, product):
        return self._patch("{}/products/{}".format(self.administration, product_id), {'product': product})
    
    def get_customer(self, customer_id):
        return self._get("{}/contacts/{}".format(self.administration, customer_id))

    def create_customer(self, customer):
        return self._post("{}/contacts".format(self.administration), {'contact': customer})

    def get_ledger_account(self, ledger_id):
        return self._get("{}/ledger_accounts/{}".format(self.administration, ledger_id))


class MoneybirdOrderLine:
    def __init__(self, product_id, quantity, description, period):
        self.description = description
        self.product_id = product_id
        self.quantity = quantity
        self.period = period

    def as_dict(self):
        return {
            "description": self.description,
            "product_id": self.product_id,
            "amount": self.quantity,
            "period": self.period,
        }


class MoneybirdOrder:
    def __init__(self, contact_id, reference):
        self.reference = reference
        self.contact_id = contact_id

        self.lines = []

    def add_line(self, line):
        self.lines.append(line)

    def as_dict(self):
        lines = [line.as_dict() for line in self.lines]

        return {
            "contact_id": self.contact_id,
            "reference": self.reference,
            "details_attributes": lines,
            "prices_are_incl_tax": True,
        }

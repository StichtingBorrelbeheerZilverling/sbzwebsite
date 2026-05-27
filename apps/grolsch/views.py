from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse_lazy
from django.views.generic import ListView, FormView, DetailView, DeleteView, View
from django.contrib import messages
from django.db import IntegrityError

from apps.grolsch.forms import CreateProductFromUrlForm, PriceChangeResolveForm
from apps.grolsch.models import Product, UnresolvedPriceChange
from apps.grolsch.management.commands.update_prices import Command



class ProductList(LoginRequiredMixin, ListView):
    model = Product

    def get_context_data(self, **kwargs):
        context = super(ProductList, self).get_context_data(**kwargs)
        context['create_form'] = CreateProductFromUrlForm()
        return context


class ProductCreate(LoginRequiredMixin, FormView):
    form_class = CreateProductFromUrlForm
    template_name = "grolsch/product_create.html"
    success_url = reverse_lazy('grolsch:products')

    def form_valid(self, form):
        url = form.cleaned_data['url']
        
        try:
            product = Product.create_from_url(self.request, url)
            product.save()
        
        except ValueError:
            messages.error(self.request, f"Could not get product from URL: {url}")
        
        except IntegrityError as e: 
            if 'UNIQUE' in e.args[0]:
                messages.error(self.request, f"A product with the same Grolsch ID already exists.")
            else:
                messages.error(self.request, f"Unknown exception: {e}" )

        except Exception as e:
            messages.error(self.request, f"Unknown exception: {e}" )

        return super(ProductCreate, self).form_valid(form)


class ProductDelete(LoginRequiredMixin, DeleteView):
    model = Product
    success_url = reverse_lazy('grolsch:products')


class PriceChangeList(LoginRequiredMixin, ListView):
    model = UnresolvedPriceChange


class PriceChangeDetail(LoginRequiredMixin, DetailView):
    model = UnresolvedPriceChange

    def get_context_data(self, **kwargs):
        context = super(PriceChangeDetail, self).get_context_data(**kwargs)
        context['form'] = PriceChangeResolveForm()
        return context


class PriceChangeResolve(LoginRequiredMixin, FormView):
    form_class = PriceChangeResolveForm
    template_name = 'grolsch/unresolvedpricechange_detail.html'
    success_url = reverse_lazy('grolsch:price_changes')

    def dispatch(self, request, *args, **kwargs):
        self.object = get_object_or_404(UnresolvedPriceChange, pk=self.kwargs['pk'])
        return super(PriceChangeResolve, self).dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super(PriceChangeResolve, self).get_context_data(**kwargs)
        context['object'] = self.object
        return context

    def form_valid(self, form):
        change_type = form.cleaned_data['price_change_type']

        if change_type == PriceChangeResolveForm.CHOICE_NEW_PRICE:
            self.object.product.last_price = self.object.new_price
            self.object.product.last_discount_price = None
            self.object.product.save()
            self.object.delete()
        elif change_type == PriceChangeResolveForm.CHOICE_DISCOUNT_PRICE:
            self.object.product.last_discount_price = self.object.new_price
            self.object.product.save()
            self.object.delete()
        else:
            raise Exception('Impossible')

        return super(PriceChangeResolve, self).form_valid(form)
    
class UpdatePrices(LoginRequiredMixin, View):
    def get(self, request):
        return redirect('grolsch:products')

    def post(self, request):
        command = Command()
        unresolved_changes = command.handle()
        if unresolved_changes:
            messages.warning(request, f"Updated prices for {len(unresolved_changes)} products. Please resolve the price changes.")
            return redirect('grolsch:price_changes')
        else:
            messages.success(request, "No price changes.")
            return redirect('grolsch:products')


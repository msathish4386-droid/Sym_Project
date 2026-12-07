from django import forms

from .models import Document


class UploadForm(forms.Form):
    file = forms.FileField(widget=forms.ClearableFileInput(attrs={"class": "form-control", "accept": ".pdf,.docx,.txt,.md"}))
    title = forms.CharField(
        max_length=255, required=False,
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Defaults to the file name"}),
    )
    visibility = forms.ChoiceField(
        choices=Document.Visibility.choices, initial=Document.Visibility.ALL,
        widget=forms.Select(attrs={"class": "form-select"}),
    )

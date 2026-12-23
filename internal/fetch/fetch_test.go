package fetch

import (
	"errors"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestName(t *testing.T) {
	for title, want := range map[string]string{
		"  A page:\n for the\ttablet ": "A page: for the tablet",
		"either/or \\ both":            "either or both",
		"v1.2 notes":                   "v1.2 notes",
		"":                             "Untitled",
		" / ":                          "Untitled",
		strings.Repeat("é", 300):       strings.Repeat("é", maxName),
	} {
		if got := Name(title); got != want {
			t.Errorf("Name(%q) = %q, want %q", title, got, want)
		}
	}
}

func TestGet(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		ask, _ := io.ReadAll(r.Body)
		switch {
		case strings.Contains(string(ask), "refused"):
			http.Error(w, "not a public address", http.StatusUnprocessableEntity)
		case strings.Contains(string(ask), "odd"):
			w.Header().Set("Content-Type", "text/html")
		default:
			w.Header().Set("Content-Type", "application/pdf")
			w.Header().Set("X-Name", "Fog%3A%20a%2Fpage")
			io.WriteString(w, "%PDF-")
		}
	}))
	defer srv.Close()

	URL = ""
	if _, _, err := Get("https://example.org/"); err != ErrNotSet {
		t.Errorf("without RM_FETCH_URL: %v", err)
	}
	URL = srv.URL
	name, body, err := Get("https://example.org/")
	if err != nil {
		t.Fatal(err)
	}
	data, _ := io.ReadAll(body)
	body.Close()
	if name != "Fog: a page.pdf" || string(data) != "%PDF-" {
		t.Errorf("got %q, %q", name, data)
	}
	var refused *Refused
	if _, _, err := Get("https://refused/"); !errors.As(err, &refused) || refused.Why != "not a public address" {
		t.Errorf("a refusal: %v", err)
	}
	if _, _, err := Get("https://odd/"); err == nil || errors.As(err, &refused) {
		t.Errorf("not a document: %v", err)
	}
}

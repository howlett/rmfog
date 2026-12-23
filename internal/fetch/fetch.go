// Package fetch talks to the fetch service: the program beside the server that turns an
// address into a document for the tablet, a PDF or an EPUB fetched as it is, any other
// page printed to PDF by a headless browser, so that no browser and no fetching of what
// users point at runs inside the server.  RM_FETCH_URL says where it is; without it,
// nothing can be added by its address.
package fetch

import (
	"bytes"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"strings"
	"time"
	"unicode"
)

// URL is the fetch service's address, from RM_FETCH_URL.
var URL = os.Getenv("RM_FETCH_URL")

// ErrNotSet is returned when RM_FETCH_URL is not set.
var ErrNotSet = fmt.Errorf("pages are fetched by the fetch service: set RM_FETCH_URL")

// Refused is the fetch service's reason for not fetching an address, for the user.
type Refused struct{ Why string }

func (e *Refused) Error() string { return e.Why }

// a page is given two minutes by the service; a large PDF may take longer to arrive
var client = &http.Client{Timeout: 10 * time.Minute}

// extensions by the service's Content-Type: what the storage makes a document from
var extensions = map[string]string{
	"application/pdf":      ".pdf",
	"application/epub+zip": ".epub",
}

// maxName is the longest name given to a document, in characters: titles run long.
const maxName = 120

// Get asks for the document at link.  filename is its name with its extension, as an
// upload's would be; the caller closes body.
func Get(link string) (filename string, body io.ReadCloser, err error) {
	if URL == "" {
		return "", nil, ErrNotSet
	}
	ask, err := json.Marshal(map[string]string{"url": link})
	if err != nil {
		return "", nil, err
	}
	resp, err := client.Post(URL+"/fetch", "application/json", bytes.NewReader(ask))
	if err != nil {
		return "", nil, err
	}
	if resp.StatusCode != http.StatusOK {
		defer resp.Body.Close()
		message, _ := io.ReadAll(io.LimitReader(resp.Body, 500))
		why := string(bytes.TrimSpace(message))
		if resp.StatusCode == http.StatusUnprocessableEntity && why != "" {
			return "", nil, &Refused{Why: why}
		}
		return "", nil, fmt.Errorf("the fetch service: %s: %s", resp.Status, why)
	}
	ext, ok := extensions[resp.Header.Get("Content-Type")]
	if !ok {
		resp.Body.Close()
		return "", nil, fmt.Errorf("the fetch service: a %q, not a document", resp.Header.Get("Content-Type"))
	}
	name, _ := url.PathUnescape(resp.Header.Get("X-Name"))
	return Name(name) + ext, resp.Body, nil
}

// Name makes a document's name of a page's title: one line, no slashes (the storage
// reads the name as a file's), not too long, never empty.
func Name(title string) string {
	clean := strings.Map(func(r rune) rune {
		if r == '/' || r == '\\' || unicode.IsControl(r) {
			return ' '
		}
		return r
	}, title)
	clean = strings.Join(strings.Fields(clean), " ")
	if r := []rune(clean); len(r) > maxName {
		clean = strings.TrimSpace(string(r[:maxName]))
	}
	if clean == "" {
		return "Untitled"
	}
	return clean
}

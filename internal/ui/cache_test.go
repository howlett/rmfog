package ui

import (
	"net/http"
	"net/http/httptest"
	"testing"

	"github.com/ddvk/rmfakecloud/internal/config"
	"github.com/gin-gonic/gin"
)

// The web page's files and the page itself are revalidated on every load, and a copy
// that is still current costs a 304.
func TestWebPageRevalidates(t *testing.T) {
	gin.SetMode(gin.TestMode)
	router := gin.New()
	New(&config.Config{}, nil, nil, nil, nil, nil, nil, nil, nil).RegisterRoutes(router)

	get := func(path, since string) *httptest.ResponseRecorder {
		w := httptest.NewRecorder()
		r := httptest.NewRequest(http.MethodGet, path, nil)
		if since != "" {
			r.Header.Set("If-Modified-Since", since)
		}
		router.ServeHTTP(w, r)
		return w
	}
	for _, path := range []string{"/assets/screenshare.js", "/assets/app.js", "/documents"} {
		w := get(path, "")
		if w.Code != http.StatusOK || w.Header().Get("Cache-Control") != "no-cache" {
			t.Errorf("%s: %d, Cache-Control %q", path, w.Code, w.Header().Get("Cache-Control"))
		}
	}
	first := get("/assets/screenshare.js", "")
	if w := get("/assets/screenshare.js", first.Header().Get("Last-Modified")); w.Code != http.StatusNotModified {
		t.Errorf("a current copy: %d, want 304", w.Code)
	}
	if w := get("/assets/no-such-file.js", ""); w.Code != http.StatusNotFound {
		t.Errorf("a missing file: %d, want 404", w.Code)
	}
}

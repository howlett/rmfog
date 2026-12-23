package fs

import (
	"os"
	"path/filepath"
	"reflect"
	"testing"

	"github.com/ddvk/rmfakecloud/internal/config"
	"github.com/ddvk/rmfakecloud/internal/storage/models"
)

// A folder's switch covers the documents directly in it; subfolders have their own.
func TestInSkippedFolder(t *testing.T) {
	in := func(parent string, skip map[string]bool) bool {
		doc := &models.HashDoc{}
		doc.MetadataFile.Parent = parent
		return inSkippedFolder(doc, skip)
	}
	books := map[string]bool{"books": true}
	for parent, want := range map[string]bool{"books": true, "fiction": false, "": false} {
		if got := in(parent, books); got != want {
			t.Errorf("Books off, in %q: skipped %v, want %v", parent, got, want)
		}
	}
	top := map[string]bool{"root": true}
	for parent, want := range map[string]bool{"": true, "books": false} {
		if got := in(parent, top); got != want {
			t.Errorf("My Files off, in %q: skipped %v, want %v", parent, got, want)
		}
	}
}

func TestIndexingSettings(t *testing.T) {
	fs := &FileSystemStorage{Cfg: &config.Config{DataDir: t.TempDir()}}
	if err := os.MkdirAll(fs.getUserPath("u"), 0700); err != nil {
		t.Fatal(err)
	}
	// nothing set: everything on
	got, err := fs.IndexingSkipped("u")
	if err != nil || len(got) != 0 {
		t.Fatalf("nothing set: %v, %v", got, err)
	}
	if err := fs.SetIndexingSkipped("u", []string{"books", "root"}); err != nil {
		t.Fatal(err)
	}
	got, err = fs.IndexingSkipped("u")
	if err != nil || !reflect.DeepEqual(got, []string{"books", "root"}) {
		t.Fatalf("read back %v, %v", got, err)
	}
	if _, err := os.Stat(filepath.Join(fs.getUserPath("u"), indexingFile+".tmp")); !os.IsNotExist(err) {
		t.Error("the temporary file was left behind")
	}
}

module rmrender

go 1.25.1

require (
	github.com/google/uuid v1.6.0
	github.com/joagonca/rmc-go v1.1.1
	github.com/pdfcpu/pdfcpu v0.11.1
	github.com/sirupsen/logrus v1.9.3
	github.com/ungerik/go-cairo v0.0.0-20240304075741-47de8851d267
)

require (
	github.com/clipperhouse/uax29/v2 v2.2.0 // indirect
	github.com/hhrutter/lzw v1.0.0 // indirect
	github.com/hhrutter/pkcs7 v0.2.0 // indirect
	github.com/hhrutter/tiff v1.0.2 // indirect
	github.com/mattn/go-runewidth v0.0.19 // indirect
	github.com/pkg/errors v0.9.1 // indirect
	golang.org/x/crypto v0.43.0 // indirect
	golang.org/x/image v0.32.0 // indirect
	golang.org/x/sys v0.37.0 // indirect
	golang.org/x/text v0.30.0 // indirect
	gopkg.in/yaml.v2 v2.4.0 // indirect
)

replace github.com/joagonca/rmc-go => ../third_party/rmc-go

# Packages for the B210-Kintex7-SWAAR release.
{ pkgs }:

let
  inherit (pkgs) lib;

  release = "swaar-1.1-preview.2";
  imageRelease = "swaar-1.1-preview.1";
  assets = "https://github.com/xlfe/B210-Kintex-7/releases/download/${imageRelease}";

  # Retain the published FPGA assets for this host-only update.
  images = {
    capability = pkgs.fetchurl {
      url = "${assets}/b210-kintex7-swaar-capability-56404a1ab7690ec0.bin";
      sha256 = "913505eb9f705135d8f5f3f6dd03ba22d23cbd118b3f1141c9d98fbfea568f40";
    };
    wideband = pkgs.fetchurl {
      url = "${assets}/b210-kintex7-swaar-wideband-b61fb8fffd2402e1.bin";
      sha256 = "1ae1c17cb009d562326ef94f357ae7b91cb25b8829348e8494385dc217e66f75";
    };
  };

  # UHD 4.11.0.0 with C0 extensions and B210 FPGA DNA selection.
  uhd-swaar = pkgs.uhd.overrideAttrs (old: {
    pname = "uhd-swaar";
    # Keep the exact upstream version: nixpkgs builds the stock images
    # download URL (uhd-images_<version>.tar.xz) from it.
    version = "4.11.0.0";
    src = builtins.fetchGit {
      url = "https://github.com/xlfe/uhd.git";
      ref = "refs/heads/B210-Kintex7-SWAAR";
      rev = "27689daf181462bd1e04a2ccc46b6bb053da5d87";
    };
  });

  # One UHD images folder per release image. Each holds the stock
  # images from the patched UHD package, with usrp_b210_fpga.bin
  # replaced by the chosen release image.
  imagesFor = name: image: pkgs.runCommand "b210-swaar-images-${name}" { } ''
    mkdir -p $out/share/uhd/images
    stock=${uhd-swaar}/share/uhd/images
    if [ -d "$stock" ]; then
      cp -r --no-preserve=mode "$stock"/. $out/share/uhd/images/
    else
      echo "warning: ${uhd-swaar.name} has no images folder; only the FPGA image is installed" >&2
    fi
    rm -f $out/share/uhd/images/usrp_b210_fpga.bin
    cp ${image} $out/share/uhd/images/usrp_b210_fpga.bin
  '';

  b210-swaar-images = lib.mapAttrs imagesFor images;

  # Host tools for capability mode.
  b210-swaar-host = pkgs.stdenv.mkDerivation {
    pname = "b210-swaar-host";
    version = release;
    src = ../host;
    sourceRoot = "host/cpp";
    nativeBuildInputs = [ pkgs.cmake pkgs.pkg-config ];
    buildInputs = [ uhd-swaar pkgs.boost ];
    postInstall = ''
      mkdir -p $out/share/b210-swaar/python
      cp ${../host/python}/*.py $out/share/b210-swaar/python/
      rm -f $out/share/b210-swaar/python/test_*.py
    '';
  };

  # Choose the image per command:
  #   b210-swaar capability uhd_usrp_probe
  #   b210-swaar wideband rx_samples_to_file --rate 56e6 ...
  #   b210-swaar path capability      (prints the image path for fpga=)
  b210-swaar = pkgs.writeShellApplication {
    name = "b210-swaar";
    runtimeInputs = [ uhd-swaar ];
    text = ''
      usage() {
        printf 'Usage: b210-swaar capability|wideband COMMAND [ARGS...]\n' >&2
        printf '       b210-swaar path capability|wideband\n' >&2
        exit 2
      }
      [ $# -ge 1 ] || usage
      case "$1" in
        capability) dir=${b210-swaar-images.capability}/share/uhd/images ;;
        wideband) dir=${b210-swaar-images.wideband}/share/uhd/images ;;
        path)
          [ $# -eq 2 ] || usage
          case "$2" in
            capability) echo ${images.capability} ;;
            wideband) echo ${images.wideband} ;;
            *) usage ;;
          esac
          exit 0
          ;;
        *) usage ;;
      esac
      shift
      [ $# -ge 1 ] || usage
      export UHD_IMAGES_DIR="$dir"
      export PYTHONPATH="${b210-swaar-host}/share/b210-swaar/python''${PYTHONPATH:+:$PYTHONPATH}"
      exec "$@"
    '';
  };

  soapyuhd-swaar = pkgs.soapyuhd.override { uhd = uhd-swaar; };
  # SoapySDR with only the patched SoapyUHD module on its plugin path.
  soapysdr-swaar = pkgs.soapysdr.override { extraPackages = [ soapyuhd-swaar ]; };
in
{
  inherit uhd-swaar b210-swaar-host b210-swaar soapyuhd-swaar soapysdr-swaar;
  b210-swaar-images-capability = b210-swaar-images.capability;
  b210-swaar-images-wideband = b210-swaar-images.wideband;
  b210-swaar-image-capability = images.capability;
  b210-swaar-image-wideband = images.wideband;
}

# NixOS module: install the patched UHD, both release images, the
# image chooser, the host tools and SoapyUHD, with UHD's udev rules.
self:
{ config, lib, pkgs, ... }:

let
  cfg = config.services.b210-swaar;
  swaar = self.packages.${pkgs.stdenv.hostPlatform.system};
in
{
  options.services.b210-swaar = {
    enable = lib.mkEnableOption "the B210-Kintex7-SWAAR images, patched UHD and tools";

    defaultImage = lib.mkOption {
      type = lib.types.enum [ "wideband" "capability" ];
      default = "wideband";
      description = ''
        FPGA image UHD loads when no other is chosen. Use
        `b210-swaar capability|wideband COMMAND` to choose per command.
      '';
    };

    soapy = lib.mkOption {
      type = lib.types.bool;
      default = true;
      description = "Install SoapySDR with SoapyUHD built against the patched UHD.";
    };
  };

  config = lib.mkIf cfg.enable {
    environment.systemPackages =
      [ swaar.uhd-swaar swaar.b210-swaar swaar.b210-swaar-host ]
      ++ lib.optional cfg.soapy swaar.soapysdr-swaar;

    environment.variables.UHD_IMAGES_DIR =
      "${swaar."b210-swaar-images-${cfg.defaultImage}"}/share/uhd/images";

    services.udev.packages = [ swaar.uhd-swaar ];
  };
}

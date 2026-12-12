{
  description = "B210-Kintex7-SWAAR: FPGA images, patched UHD and host tools";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs = { self, nixpkgs }:
    let
      systems = [ "x86_64-linux" "aarch64-linux" ];
      forAll = f: nixpkgs.lib.genAttrs systems (system: f nixpkgs.legacyPackages.${system});
    in
    {
      packages = forAll (pkgs:
        let
          swaar = import ./nix/packages.nix { inherit pkgs; };
        in
        swaar // { default = swaar.b210-swaar; });

      overlays.default = final: prev: import ./nix/packages.nix { pkgs = final; };

      nixosModules.default = import ./nix/module.nix self;
    };
}

open Hardcaml
open Signal

module I = struct
  type 'a t = {
    is_jmp  : 'a;
    cond     : 'a [@bits 4];
    pin_sel  : 'a [@bits 4];
    evt_sel  : 'a [@bits 3];
    has_link : 'a;

    z        : 'a;
    c        : 'a;
    t        : 'a;
    osre     : 'a;
    rxf      : 'a;
    txe      : 'a;
    ser_busy : 'a;
    crc_ok   : 'a;

    x    : 'a [@bits 16];
    y    : 'a [@bits 16];
    pins : 'a [@bits 16];
    evt  : 'a [@bits 8];
  } [@@deriving hardcaml]
end

module O = struct
  type 'a t = {
    taken  : 'a;
    decr_x : 'a;
    decr_y : 'a;
  } [@@deriving hardcaml]
end

let create (i : _ I.t) : _ O.t = 
  let open Chronio_isa in

  let pin_val = mux i.pin_sel (bits_lsb i.pins) in
  let evt_val = mux i.evt_sel (bits_lsb i.evt) in

  let cond_met =
    mux i.cond
      [ vdd;                        (* 0x0 ALWAYS *)
        i.z;                        (* 0x1 Z *)
        ~:(i.z);                    (* 0x2 NZ *)
        i.c;                        (* 0x3 C *)
        ~:(i.c);                    (* 0x4 NC *)
        i.x <>:. 0;                 (* 0x5 X_DEC *)
        i.y <>:. 0;                 (* 0x6 Y_DEC *)
        pin_val;                    (* 0x7 PIN *)
        ~:pin_val;                  (* 0x8 NPIN *)
        i.osre;                     (* 0x9 OSRE *)
        i.rxf;                      (* 0xA RXF *)
        i.txe;                      (* 0xB TXE *)
        i.ser_busy &: i.has_link;   (* 0xC SERBUSY *)
        i.t;                        (* 0xD T *)
        evt_val;                    (* 0xE EVT *)
        i.crc_ok &: i.has_link;     (* 0xF CRCOK *)
      ]
  in

  let taken  = i.is_jmp &: cond_met in
  let decr_x = i.is_jmp &: (i.cond ==: Cond.to_signal X_DEC) in
  let decr_y = i.is_jmp &: (i.cond ==: Cond.to_signal Y_DEC) in

{ O. 
    taken; 
    decr_x; 
    decr_y 
}

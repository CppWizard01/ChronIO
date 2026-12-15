open Hardcaml
open Signal

module Global = struct
  module I = struct
    type 'a t = {
      clk     : 'a;
      rst     : 'a;
      evt_set      : 'a;
      evt_clr      : 'a;
      evt_clr_mask : 'a [@bits 8];
      evt_idx      : 'a [@bits 3];
      evt_we  : 'a;
      evt_din : 'a [@bits 8];
    } [@@deriving hardcaml]
  end

  module O = struct
    type 'a t = {
      time : 'a [@bits 16];
      evt  : 'a [@bits 8];
    } [@@deriving hardcaml]
  end

  let create (i : _ I.t) : _ O.t =
    let spec = Reg_spec.create ~clock:i.clk ~clear:i.rst () in
    let time_r = Always.Variable.reg spec ~width:16 in
    let evt = Always.Variable.reg spec ~width:8 in
    let ohv = binary_to_onehot i.evt_idx in
    let set_mask = mux2 i.evt_set ohv (zero 8) in
    let clr_mask = mux2 i.evt_clr ohv (zero 8) |: i.evt_clr_mask in
    Always.(
      compile [
        time_r <-- time_r.value +:. 1;
        if_
          i.evt_we
          [ evt <-- i.evt_din ]
          [ evt <-- ((evt.value |: set_mask) &: ~:clr_mask) ];
      ]);
    { O.
      time = time_r.value;
      evt = evt.value;
    }
end

module Port = struct
  module I = struct
    type 'a t = {
      clk         : 'a;
      rst         : 'a;
      time        : 'a [@bits 16];
      req         : 'a;
      req_blk     : 'a;
      req_dir     : 'a;
      req_mask    : 'a [@bits 16];
      req_val     : 'a [@bits 16];
      tcmp_we     : 'a;
      tcmp_din    : 'a [@bits 16];
      sync_en     : 'a;
      sync_offset : 'a [@bits 15];
      sync_tcmp   : 'a;
      tstamp_we   : 'a;
      tstamp_din  : 'a [@bits 16];
      tper_we     : 'a;
      tper_din    : 'a [@bits 16];
    } [@@deriving hardcaml]
  end

  module O = struct
    type 'a t = {
      tcmp    : 'a [@bits 16];
      tper    : 'a [@bits 16];
      tstamp  : 'a [@bits 16];
      at_due  : 'a;
      at_late : 'a;
      at_busy : 'a;
      at_fire : 'a;
      at_wake : 'a;
      at_dir  : 'a;
      at_mask : 'a [@bits 16];
      at_val  : 'a [@bits 16];
    } [@@deriving hardcaml]
  end

  let create (i : _ I.t) : _ O.t =
    let spec = Reg_spec.create ~clock:i.clk ~clear:i.rst () in
    let spec_no_rst = Reg_spec.create ~clock:i.clk () in
    let tcmp = Always.Variable.reg spec ~width:16 in
    let tper = Always.Variable.reg spec ~width:16 in
    let tstamp = Always.Variable.reg spec ~width:16 in
    let pend_vld = Always.Variable.reg spec ~width:1 in
    let pend_blk = Always.Variable.reg spec_no_rst ~width:1 in
    let pend_dir = Always.Variable.reg spec_no_rst ~width:1 in
    let pend_mask = Always.Variable.reg spec_no_rst ~width:16 in
    let pend_val = Always.Variable.reg spec_no_rst ~width:16 in
    let delta = tcmp.value -: i.time in
    let delta_neg = msb delta in
    let at_due = (tcmp.value ==: i.time) |: delta_neg in
    let pend_fire = pend_vld.value &: at_due in
    let at_fire = (i.req |: pend_vld.value) &: at_due in
    let at_late = at_fire &: delta_neg in
    let wait_sync     = i.tstamp_we &: i.sync_tcmp in
    let tcmp_wait_sum = i.tstamp_din +: tper.value in
    let tcmp_at_sum   = tcmp.value +: tper.value in
    let tcmp_sync_sum =
      mux2 (i.sync_offset <>:. 0) (i.time +: (gnd @: i.sync_offset)) (i.time +: tper.value)
    in
    let req_defer = i.req &: ~:(pend_vld.value) &: ~:at_due in
    Always.(
      compile [
        when_ i.tper_we [ tper <-- i.tper_din ];
        when_ i.tstamp_we [ tstamp <-- i.tstamp_din ];
        if_
          pend_fire
          [ pend_vld <-- gnd ]
          [ when_
              req_defer
              [ pend_vld <-- vdd;
                pend_blk <-- i.req_blk;
                pend_dir <-- i.req_dir;
                pend_mask <-- i.req_mask;
                pend_val <-- i.req_val;
              ];
          ];
        if_ i.tcmp_we [
          tcmp <-- i.tcmp_din;
        ] @@ elif i.sync_en [
          tcmp <-- tcmp_sync_sum;
        ] @@ elif wait_sync [
          tcmp <-- tcmp_wait_sum;
        ] @@ elif at_fire [
          tcmp <-- tcmp_at_sum;
        ] [];
      ]);
    { O.
      tcmp = tcmp.value;
      tper = tper.value;
      tstamp = tstamp.value;
      at_due;
      at_late;
      at_busy = pend_vld.value;
      at_fire;
      at_wake = pend_fire &: pend_blk.value;
      at_dir = mux2 pend_fire pend_dir.value i.req_dir;
      at_mask = mux2 pend_fire pend_mask.value i.req_mask;
      at_val = mux2 pend_fire pend_val.value i.req_val;
    }
end

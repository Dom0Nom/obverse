// Behavioural 1024 x 32 single-port SRAM with the interface of the IHP macro.
// Contents are unknown until written, as on silicon.
`default_nettype none
module RM_IHPSG13_1P_1024x32_c2_bm_bist (
    input  wire A_CLK, A_MEN, A_WEN, A_REN, input wire [9:0] A_ADDR, input wire [31:0] A_DIN, input wire A_DLY,
    output reg [31:0] A_DOUT, input wire [31:0] A_BM, input wire A_BIST_CLK, A_BIST_EN, A_BIST_MEN, A_BIST_WEN,
    A_BIST_REN, input wire [9:0] A_BIST_ADDR, input wire [31:0] A_BIST_DIN, A_BIST_BM);
  reg [31:0] mem [0:1023];
  always @(posedge A_CLK) if (A_MEN) begin
    if (A_WEN) mem[A_ADDR] <= (A_DIN & A_BM) | (mem[A_ADDR] & ~A_BM);
    if (A_REN) A_DOUT <= #2 mem[A_ADDR];
  end
endmodule
